"""Typed database imports. Validate every key and conversion before touching Redis."""

import asyncio
import json
import sqlite3
from contextlib import closing

from . import csv_fields, import_sources as src, json_import as ji


def convert(raw, kind, column, number):
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raise ValueError("Binary columns must be excluded.")
    text = str(raw)
    try:
        if kind == "boolean" and text.lower() in ("t", "f"):
            return text.lower() == "t"
        if kind == "json":
            value = json.loads(
                text,
                object_pairs_hook=ji.unique_pairs,
                parse_constant=ji.reject_constant,
            )
            json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
            return value
        return csv_fields.convert(text, kind)
    except (ValueError, OverflowError, RecursionError):
        raise ji.field_error("Cannot convert database value.", column, number) from None


def validate_sample(data, cfg):
    abbreviated = set(data.get("abbreviated", []))
    for i, row in enumerate(data.get("rows", []), 1):
        for column, kind in cfg.db_types.items():
            if column not in abbreviated:
                convert(row[column], kind, column, i)


def payload(row, cfg, number):
    values = {
        name: convert(row[name], cfg.db_types.get(name, "string"), name, number)
        for name in cfg.columns
    }
    if cfg.command == "hset":
        return {name: ji.encode(v) for name, v in values.items()}
    if cfg.value:
        return ji.encode(values[cfg.value])
    return ji.encode(values)


def stage_row(out, idx, cfg, row, i):
    key = src.check_row(idx, cfg, row, i)
    out.write(json.dumps([key, payload(row, cfg, i)], ensure_ascii=False) + "\n")


def stage_sqlite(path, cfg, staged):
    meta = src.sqlite_info(path, cfg, metadata_only=True)
    query = src.select_query(cfg, meta, "sqlite")
    with (
        src.sqlite_readonly(path, cfg.timeout) as con,
        closing(sqlite3.connect("")) as idx,
        staged.open("x", encoding="utf-8") as out,
    ):
        idx.execute("CREATE TABLE seen(k TEXT PRIMARY KEY)")
        cur = con.execute(query)
        names = [d[0] for d in cur.description]
        count = 0
        for count, row in enumerate(cur, 1):
            stage_row(out, idx, cfg, dict(zip(names, row)), count)
        return count


async def stage_jdbc(profile, cfg, staged):
    meta = await src.catalog(profile, cfg)
    query = src.select_query(cfg, meta, profile["product"])
    names = list(dict.fromkeys(cfg.keys + cfg.columns))
    proc = await asyncio.create_subprocess_exec(
        *src.JAVA,
        "ImportCatalog",
        env=src.catalog_env(profile, cfg, "stream", query),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=16 * 1024 * 1024,
    )
    try:
        with (
            closing(sqlite3.connect("")) as idx,
            staged.open("x", encoding="utf-8") as out,
        ):
            idx.execute("CREATE TABLE seen(k TEXT PRIMARY KEY)")
            count = 0
            while True:
                try:
                    line = await asyncio.wait_for(
                        proc.stdout.readline(), cfg.timeout + 10
                    )
                    item = json.loads(line)
                except asyncio.TimeoutError:
                    raise ValueError(src.DB_ERRORS["timeout"]) from None
                except (ValueError, UnicodeError, RecursionError):
                    raise ValueError(
                        "Cannot read database row. Check column sizes and connection."
                    ) from None
                if isinstance(item, dict):
                    if "error" in item:
                        raise ValueError(
                            src.DB_ERRORS.get(item["error"], src.DB_ERRORS["connect"])
                        )
                    if item.get("records") != count or await proc.wait():
                        raise ValueError(src.DB_ERRORS["connect"])
                    return count
                if not isinstance(item, list) or len(item) != len(names):
                    raise ValueError(src.DB_ERRORS["schema"])
                count += 1
                stage_row(out, idx, cfg, dict(zip(names, item)), count)
                if count % 256 == 0:
                    await asyncio.sleep(0)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.communicate()


async def write(path, cfg, source, target, directory, status):
    staged = directory / "database.jsonl"
    if path is not None:
        count = await asyncio.to_thread(stage_sqlite, path, cfg, staged)
    else:
        count = await stage_jdbc(source, cfg, staged)
    status(phase="write", records=count, processed=0)
    if count:
        await ji.write_staged(staged, count, cfg, target, status)
