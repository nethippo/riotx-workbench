"""Execution of typed imports, sharing the job queue and run history."""

import asyncio
import csv
import os
import re
import sqlite3
import tempfile
import time
from pathlib import Path

import ijson
from redis.exceptions import RedisError
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from . import import_sources as src, import_special as special, ingest, json_import, db_values

FORMAT_ERRORS = (
    OSError,
    UnicodeError,
    csv.Error,
    sqlite3.Error,
    ijson.JSONError,
    OverflowError,
    RecursionError,
)
INVALID = "Unable to read input. Check its format, encoding and schema."


def validate(job, cfg, target, source=None):
    mode = job["source_mode"]
    if (
        src.MODES.get(mode) != job["kind"]
        or job.get("arguments")
        or job.get("options")
        or job.get("connector")
    ):
        raise ValueError("Invalid options for a guided import.")
    if target.get("product", "redis") not in ("redis", "enterprise"):
        raise ValueError("The target must be Redis")
    if mode in src.FILES:
        if source or not job.get("file_id"):
            raise ValueError("Select an input file.")
    else:
        products = src.JDBC if mode == "jdbc" else {"redis", "enterprise"}
        if not source or source.get("product", "redis") not in products or job.get("file_id"):
            raise ValueError("Select a valid source connection.")
        if source["url"] == target["url"]:
            raise ValueError("Source and target must be different")
    if mode == "rdb" and target.get("deployment") == "active-active":
        raise ValueError("Managed writes do not support Active-Active targets")
    if job.get("watch_file") and (
        mode == "rdb" and cfg.replace or mode == "stream_file" and not cfg.preserve
    ):
        raise ValueError("This write mode requires manual execution.")
    cfg.validate_mapping(mode)


async def target_check(profile, mode, cfg):
    client = ingest.client(profile)
    try:
        await client.ping()
        if mode in {"csv", "json", "jsonl", "jdbc", "sqlite", "rdb", "stream_file"}:
            names = {"stream_file": ["eval", "xadd", "xrange"], "rdb": ["restore", "eval"]}.get(
                mode, [cfg.command]
            )
            for name in names:
                try:
                    info = await client.execute_command("COMMAND INFO", name)
                except (TypeError, IndexError, KeyError):
                    info = None
                if not info or isinstance(info, list) and not info[0]:
                    raise ValueError("The target does not support the selected command.")
    except RedisError as e:
        raise ValueError("Check target connectivity, authentication and command permissions.") from e
    finally:
        await client.aclose()


async def preview(mode, cfg, path=None, profile=None, mask=True, inspect=False, validate=False):
    cfg.validate_mapping(mode, False)
    try:
        if mode == "jdbc":
            data = await src.catalog(profile, cfg)
            if cfg.table:
                query = src.select_query(cfg, data, profile["product"])
                data = await src.catalog(profile, cfg, query=query)
        elif mode == "sqlite":
            data = await asyncio.to_thread(
                src.sqlite_info, path, cfg, inspect and bool(cfg.keys and cfg.columns)
            )
        elif mode == "rdb":
            return await special.rdb(path, cfg, mask=mask)
        elif mode == "stream_file":
            return await asyncio.to_thread(special.stream_data, path, cfg, inspect)
        elif mode in ("redis", "redis_stream"):
            c = ingest.client(profile)
            try:
                return {
                    "records": await c.xlen(cfg.stream) if mode == "redis_stream" else await c.dbsize()
                }
            finally:
                await c.aclose()
        else:
            data = await asyncio.to_thread(src.file_rows, path, cfg, mode, None, inspect, validate)
        if (cfg.keys or cfg.row_in_key) and data.get("rows"):
            json_mode = mode in ("json", "jsonl")
            data["examples"] = [
                cfg.key(r, i, json_mode=json_mode) for i, r in enumerate(data["rows"], 1)
            ]
        if cfg.csv_indexed:
            data["rows"] = [{k: row[k] for k in data["columns"]} for row in data["rows"]]
        if cfg.db_types and validate:
            db_values.validate_sample(data, cfg)
        return data
    except FORMAT_ERRORS as exc:
        raise ValueError(INVALID) from exc


def native_args(job, cfg, profile, target, file_path=None, query=None, normalized=None):
    mode = job["source_mode"]
    if json_import.literal_writer(mode, cfg, job.get("file_source")):
        if cfg.csv_indexed:
            raise ValueError("Indexed CSV requires the Workbench file writer.")
        if cfg.row_in_key or cfg.row_in_value:
            raise ValueError("Row number templates require the Workbench file writer.")
        raise ValueError("JSON fields must be written as literal data.")
    args = ["riotx", job["kind"], "--progress=LOG", "--batch=" + str(cfg.batch), "--threads=1"]
    env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "JAVA_HOME", "LANG", "TZ"}}

    def connect(p, prefix=""):
        args.append("--" + prefix + "uri=" + p["url"])
        if p.get("cluster"):
            args.append("--" + prefix + "cluster")
        for field, key in [("username", "USER"), ("password", "PASS")]:
            if p.get(field):
                env["RIOT_" + ("TARGET_" if prefix else "REDIS_") + key] = p[field]

    if cfg.rate:
        args.append("--rate=" + str(cfg.rate))
    if mode in ("redis", "redis_stream"):
        connect(profile)
        connect(target, "target-")
        if mode == "redis_stream":
            args.extend(["--idle-timeout=2s", cfg.stream + "=" + cfg.offset, "hset", cfg.template])
        else:
            args.append("--key-pattern=" + cfg.pattern)
            args.extend(["--key-type=" + cfg.datatype, "--key-regex=(?<wbsourcekey>.+)"])
            template = cfg.prefix + "#{wbsourcekey}"
            args.extend(
                ["set", template, "--value=value"]
                if cfg.datatype == "string"
                else ["hset", template, "--exclude=wbsourcekey"]
            )
        return args, env
    connect(target)
    if mode in ("jdbc", "sqlite"):
        args[:1] = src.JAVA + ["WorkbenchRiotx"]
        if mode == "jdbc":
            env.update(src.db_env(profile))
            url = src.jdbc_url(profile, cfg.db_name)
        else:
            url = "jdbc:sqlite:" + file_path.resolve().as_uri() + "?mode=ro&immutable=1"
            args.append("--jdbc-driver=org.sqlite.JDBC")
        args.extend(
            [
                "--jdbc-url=" + url,
                "--jdbc-pool=1",
                "--fetch=" + str(cfg.fetch),
                "--query-timeout=" + str(cfg.timeout) + "s",
                query,
            ]
        )
    else:
        args.extend(["--type=jsonl", str(normalized)])
    args.extend([cfg.command, cfg.template])
    if cfg.command == "hset":
        args.extend("--include=" + name for name in cfg.columns)
    if cfg.command == "set" and cfg.value:
        args.append("--value=" + cfg.value)

    return args, env


async def native(args, env, status):
    proc = await asyncio.create_subprocess_exec(
        *args,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        limit=1024 * 1024,
    )
    last = time.monotonic()
    processed = None
    try:
        # RIOTX diagnostics can contain literal data, credentials and SQL.
        # Only forward numeric progress and fixed error categories.
        reason = "RIOTX import failed. Check mapping, database access and target permissions."
        async for line in proc.stdout:
            msg = line.decode(errors="replace")
            if "Unknown option" in msg or "Missing required" in msg:
                reason = "RIOTX rejected the import options."
            elif re.search("WRONGTYPE|NOPERM|NOAUTH|WRONGPASS", msg):
                reason = "Check target connectivity, authentication and command permissions."
            elif re.search("Access denied|authentication failed", msg, re.I):
                reason = src.DB_ERRORS["auth"]
            elif "SSLHandshakeException" in msg:
                reason = src.DB_ERRORS["tls"]
            match = re.search(r"\]\s*([\d,]+)\s*/", msg) or re.search(
                r"([\d,]+)\s+(?:items|records|keys|rows|messages)\b", msg, re.I
            )
            if match:
                processed = int(match[1].replace(",", ""))
                if time.monotonic() - last >= 0.5:
                    status(processed=processed)
                    last = time.monotonic()
        if processed is not None:
            status(processed=processed)
        if await proc.wait():
            raise ValueError(reason)
    finally:
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()


async def run(job, source, target, directory, audit, status, log):
    mode = job["source_mode"]
    cfg = src.Config(**job["import_config"])
    validate(job, cfg, target, source)
    status(phase="validate")
    await target_check(target, mode, cfg)
    path = directory / job["file_source"]["snapshot_file"] if mode in src.FILES else None
    if mode in ("rdb", "stream_file"):
        dest = ingest.client(target)
        try:
            if mode == "rdb":
                status(phase="restore")
                await special.rdb(path, cfg, dest, target, job["_ingest_settings"], audit, status)
            else:
                # Retrying XADD * after a disconnect can duplicate an acknowledged event.
                if not cfg.preserve:
                    dest.set_retry(Retry(NoBackoff(), 0))
                await special.replay(path, cfg, dest, status)
        finally:
            await dest.aclose()
        return
    query = None
    status(phase="read")
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        if mode in ("jdbc", "sqlite") and cfg.db_types:
            log("Workbench · DB")
            await db_values.write(path, cfg, source, target, Path(tmp), status)
            return
        if json_import.literal_writer(mode, cfg, job.get("file_source")):
            log("Workbench · CSV" if mode == "csv" else "Workbench · JSON")
            await json_import.write(path, mode, cfg, target, Path(tmp), status)
            return
        normalized = Path(tmp) / "records.jsonl"
        if mode in ("jdbc", "sqlite"):
            data = await preview(mode, cfg, path, source, inspect=True)
            query = src.select_query(cfg, data, "sqlite" if mode == "sqlite" else source["product"])
            status(records=data.get("records"))
        elif mode in ("csv", "jsonl", "json"):

            def prepare():
                with normalized.open("x", encoding="utf-8") as output:
                    return src.file_rows(path, cfg, mode, output)["records"]

            status(records=await asyncio.to_thread(prepare))
        if mode == "redis_stream":
            cli = ingest.client(source)
            try:
                status(records=await cli.xlen(cfg.stream))
            finally:
                await cli.aclose()
        args, env = native_args(job, cfg, source, target, path, query, normalized)
        status(phase="write")
        log("RIOTX · " + job["kind"])
        await native(args, env, status)
