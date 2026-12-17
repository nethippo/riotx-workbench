"""Redis snapshot isolation and ordered Stream event playback."""

import asyncio
import json
import os
import re
import shutil
import time
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path

import redis.asyncio as redis
from redis.exceptions import ResponseError, RedisError

from .import_sources import rows
from .ingest import FILTERED_DUMP, SafeWriter, INTERNAL_PREFIX

EXCHANGE = Path(os.environ.get("RDB_EXCHANGE", "/exchange"))
RDB_LOCK = asyncio.Lock()


@asynccontextmanager
async def snapshot(path, database):
    if not os.getenv("RDB_EXCHANGE") or not EXCHANGE.is_dir():
        raise ValueError("Enable the isolated RDB worker.")
    async with RDB_LOCK:
        folder = EXCHANGE / uuid.uuid4().hex
        folder.mkdir(mode=0o700)
        client = redis.Redis(unix_socket_path=str(folder / "redis.sock"), db=database, socket_timeout=6)
        try:
            with path.open("rb") as src, (folder / "dump.rdb").open("xb") as out:
                if not re.fullmatch(b"REDIS[0-9]{4}", src.read(9)):
                    raise ValueError("Invalid RDB header.")
                src.seek(0)
                while block := await asyncio.to_thread(src.read, 1024 * 1024):
                    await asyncio.to_thread(out.write, block)
            (folder / "ready").touch()
            for _ in range(1200):
                if (folder / "invalid").exists() or (folder / "done").exists():
                    raise ValueError("RDB integrity, module or version check failed.")
                if (folder / "redis.sock").exists():
                    try:
                        if await client.ping():
                            break
                    except RedisError:
                        pass
                await asyncio.sleep(0.25)
            else:
                raise ValueError("Timed out waiting for the RDB worker.")
            yield client, folder
        finally:
            await client.aclose()
            if (folder / "loading").exists():
                (folder / "stop").touch()
                for _ in range(30):
                    if (folder / "done").exists():
                        break
                    await asyncio.sleep(0.1)
            await asyncio.to_thread(shutil.rmtree, folder, True)


async def rdb(path, cfg, target=None, profile=None, settings=None, audit=None, status=None, mask=True):
    data = {"records": 0, "rows": []}
    async with snapshot(path, cfg.database) as (src, folder):
        dbs = await src.info("keyspace")
        data["databases"] = {k[2:]: v["keys"] for k, v in dbs.items() if k.startswith("db")}
        if str(cfg.database) not in data["databases"]:
            if target:
                raise ValueError("Selected logical database is empty or missing.")
            return data
        data["total"] = await src.dbsize()
        counts = Counter()
        if target:
            writer = SafeWriter(
                target, profile, settings, audit, "observe" if cfg.replace else "skip", status
            )
            await writer.prepare()
        tick = time.monotonic()
        async for key in src.scan_iter(match=cfg.pattern, count=200):
            if time.monotonic() - tick > 1:
                (folder / "loading").touch()
                if status:
                    status(phase="restore", processed=data["records"], **counts)
                tick = time.monotonic()
            if key.startswith(INTERNAL_PREFIX):
                continue
            kind = (await src.type(key)).decode()
            if kind == "none" or cfg.datatype and kind != cfg.datatype:
                continue
            if kind not in {"string", "list", "hash", "zset", "set", "stream"}:
                raise ValueError("Unsupported RDB data type.")
            data["records"] += 1
            if not target:
                if len(data["rows"]) < 20:
                    data["rows"].append(
                        {
                            "key": "***" if mask else key.decode(errors="replace"),
                            "type": kind,
                            "ttl_ms": await src.pttl(key),
                        }
                    )
                continue
            start = time.monotonic()
            payload, ttl = await src.eval(
                FILTERED_DUMP, 1, key, kind, settings["max_document_mib"] * 1024 * 1024
            )
            if ttl == -4:
                raise ValueError("RDB key exceeds the configured size limit.")
            if payload is None or ttl == -2:
                counts["expired"] += 1
                continue
            outcome = await writer.write(
                key, payload, expires_at=start + ttl / 1000 if ttl >= 0 else None, phase="restore"
            )
            counts[outcome] += 1
        if status:
            status(processed=data["records"], **counts)
        return data


def event(row, cfg):
    if cfg.stream_format == "xrange":
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError("Invalid XRANGE entry.")
        sid, fields = row
        key = cfg.stream
    else:
        if not isinstance(row, dict):
            raise ValueError("Expected JSON objects.")
        key = cfg.stream or row.get("stream")
        sid = row.get("id")
        fields = row.get("fields", {k: v for k, v in row.items() if k not in ("stream", "id")})
    if not isinstance(key, str) or not key.strip() or key.startswith("wb:dedup:") or len(key) > 256:
        raise ValueError("Invalid stream key.")
    if isinstance(fields, dict):
        fields = [x for pair in fields.items() for x in pair]
    if (
        not isinstance(fields, list)
        or not fields
        or len(fields) % 2
        or any(not isinstance(v, (str, int, float, bool)) for v in fields)
    ):
        raise ValueError("Invalid stream fields.")
    if cfg.preserve:
        if not isinstance(sid, str) or not re.fullmatch(r"(0|[1-9]\d{0,19})-(0|[1-9]\d{0,19})", sid):
            raise ValueError("Expected a stream ID in milliseconds-sequence format.")
        if max(map(int, sid.split("-"))) >= 2**64:
            raise ValueError("Invalid stream ID.")
    return (
        key,
        sid if cfg.preserve else "*",
        [str(v) if isinstance(v, str) else json.dumps(v, allow_nan=False) for v in fields],
    )


def stream_data(path, cfg, inspect=False):
    previous = {}
    sample = []
    count = 0
    for count, row in enumerate(rows(path, cfg.stream_format, cfg), 1):
        key, sid, fields = event(row, cfg)
        if len(previous) >= 10000 and key not in previous:
            raise ValueError("Too many streams in one file.")
        pair = tuple(map(int, sid.split("-"))) if cfg.preserve else (0, 0)
        if cfg.preserve and pair <= previous.get(key, (0, 0)):
            raise ValueError(f"Stream IDs must increase · {count}")
        previous[key] = pair
        if count <= 20:
            sample.append({"stream": key, "id": sid, "fields": fields})
        if not inspect and count == 20:
            break
    if not count:
        raise ValueError("Empty input.")
    return {"rows": sample, "records": count if inspect else None, "streams": len(previous)}


# A single-key script compares raw ordered pairs, including repeated field names.
# No retry with a fresh ID after an uncertain acknowledgement.
APPEND = """
local id=ARGV[1]
local result=redis.pcall('XADD',KEYS[1],unpack(ARGV))
if type(result)=='string' then return {1,result} end
if id=='*' then return result end
local found=redis.call('XRANGE',KEYS[1],id,id,'COUNT',1)
if #found==0 or #found[1][2]~=#ARGV-1 then return result end
for i=2,#ARGV do if found[1][2][i-1]~=ARGV[i] then return {2,id} end end
return {0,id}
"""


async def replay(path, cfg, target, status):
    await asyncio.to_thread(stream_data, path, cfg, True)
    counters = Counter()
    tick = start = time.monotonic()
    for n, row in enumerate(rows(path, cfg.stream_format, cfg), 1):
        key, sid, fields = event(row, cfg)
        try:
            result, last = await target.eval(APPEND, 1, key, sid, *fields)
            if result == 2:
                raise ResponseError("ID conflict")
        except ResponseError as exc:
            status(conflict=1, row=n, **counters)
            raise ValueError(f"Stream ID conflict or write rejected · {n}") from exc
        except RedisError:
            status(unknown=1, row=n, **counters)
            raise
        counters["added" if result else "skipped"] += 1
        if n == 1 or time.monotonic() - tick > 1:
            tick = time.monotonic()
            status(phase="append", processed=n, last_id=last.decode(), **counters)
        if cfg.rate:
            await asyncio.sleep(max(0, start + n / cfg.rate - time.monotonic()))
    status(processed=n, last_id=last.decode(), stream_length=await target.xlen(key), **counters)
