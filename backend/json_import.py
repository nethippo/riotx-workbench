"""JSON import. Treat property names as data, never as SQL, SpEL or CLI options."""

import asyncio
import json
import re
import sqlite3
import time
from contextlib import closing

import ijson
from redis.exceptions import RedisError

from .ingest import client


def field_error(message, field, row=None):
    # Return the field, never its value. The translation layer preserves the suffix.
    name = json.dumps(field[:120], ensure_ascii=False)
    return ValueError(f"{message} · {name}" + (f" · #{row}" if row else ""))


class UniqueObject(dict):
    def __setitem__(self, name, value):
        if name in self:
            raise field_error("Duplicate JSON field", name)
        super().__setitem__(name, value)


def unique_pairs(pairs):
    result = UniqueObject()
    for name, value in pairs:
        result[name] = value
    return result


def reject_constant(_):
    raise ValueError("Invalid JSON number.")


def read_document(path):
    with path.open("rb") as f:
        return json.load(f, object_pairs_hook=unique_pairs, parse_constant=reject_constant)


def array_items(f, path):
    """Consume a literal property path, including names containing dots and spaces.

    ijson's dotted prefix cannot distinguish {"a.b": ...} from {"a":{"b": ...}}.
    Track object keys instead and construct at most one array item at a time.
    """
    tokens = iter(ijson.basic_parse(f, use_float=True))
    found = False

    def read(location):
        nonlocal found
        kind, value = next(tokens)
        if location == path:
            if kind != "start_array":
                raise field_error("Expected an array at this field", path[-1])
            found = True
            for event, value in tokens:
                if event == "end_array":
                    return
                if event != "start_map":
                    raise field_error("Array entries must be objects", path[-1])
                builder = ijson.ObjectBuilder(map_type=UniqueObject)
                builder.event(event, value)
                depth = 1
                for event, value in tokens:
                    builder.event(event, value)
                    depth += (event in ("start_map", "start_array")) - (
                        event in ("end_map", "end_array")
                    )
                    if not depth:
                        break
                yield builder.value
        elif kind == "start_map" and location == path[: len(location)]:
            seen = set()
            for event, name in tokens:
                if event == "end_map":
                    return
                if name in seen:
                    raise field_error("Duplicate JSON field", name)
                seen.add(name)
                yield from read(location + [name])
        elif kind in ("start_map", "start_array"):
            depth = 1
            for event, _ in tokens:
                depth += (event in ("start_map", "start_array")) - (event in ("end_map", "end_array"))
                if not depth:
                    return

    yield from read([])
    if next(tokens, None) is not None or not found:
        raise field_error("Array field not found", path[-1])


def arrays(obj, path=()):
    if len(path) >= 16:
        return
    for k, v in obj.items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            yield {"path": [*path, k], "count": len(v)}
        elif isinstance(v, dict):
            yield from arrays(v, (*path, k))


def suggest(samples, columns):
    candidates = []
    for name in columns:
        if name.startswith("$") or not name.strip():
            continue
        values = [row.get(name) for row in samples]
        if not all(
            isinstance(v, (str, int))
            and not isinstance(v, bool)
            and str(v).strip()
            and len(str(v).encode()) <= 1024
            for v in values
        ):
            continue
        if len(set(map(str, values))) == len(values):
            candidates.append(name)
    for label in ("id", "serialnumber", "uuid", "bom-ref", "_id", "ref", "key"):
        for field in candidates:
            if field.lower() == label:
                return field
    return next(
        (k for k in candidates if k.lower() not in {"bomformat", "specversion", "version", "type"}), None
    )


def extra_preview(path, mode, cfg, samples, columns):
    root = "lines"
    choices = []
    if mode == "json":
        with path.open("rb") as f:
            if f.read(3) != b"\xef\xbb\xbf":
                f.seek(0)
            root = "array" if next(ijson.basic_parse(f))[0] == "start_array" else "object"
        if root == "object" and not cfg.json_path:
            choices = list(arrays(samples[0]))
    nested = [k for k in columns if any(isinstance(r.get(k), (list, dict)) for r in samples)]
    suggested = suggest(samples, columns)
    return {
        "root": root,
        "arrays": choices,
        # Keep first-row key previews accurate even when compact_sample abbreviates the array.
        "array_lengths": {k: len(v) for k, v in samples[0].items() if isinstance(v, list)},
        "nested": nested,
        "suggested_key": suggested,
        "suggested_command": "json.set" if nested else "hset",
    }


def compact_sample(row):
    # The API sample is bounded separately from the actual, untouched input.
    result = {}
    for key, value in row.items():
        if isinstance(value, list):
            value = f"[{len(value)}]"
        elif isinstance(value, dict):
            value = "{" + str(len(value)) + "}"
        elif isinstance(value, str) and len(value) > 240:
            value = value[:240] + "…"
        result[key] = value
        if len(result) >= 40:
            break
    return result


def literal_writer(mode, cfg, source=None):
    return mode in ("json", "jsonl") and (
        cfg.json_whole
        or cfg.json_document
        or bool(cfg.json_path)
        or bool(source and source.get("array_key"))
        or any(not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,127}", k) for k in cfg.keys + cfg.columns)
    )


def encode(value):
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def stage(path, mode, cfg, target):
    """Check all keys before the first write. Store only data in a private run directory."""
    from .import_sources import rows, check_row

    count = 0
    with closing(sqlite3.connect("")) as idx, target.open("x", encoding="utf-8") as out:
        idx.execute("CREATE TABLE seen(k TEXT PRIMARY KEY)")
        for count, row in enumerate(rows(path, mode, cfg), 1):
            if not isinstance(row, dict):
                raise ValueError(f"Expected JSON objects. · #{count}")
            key = check_row(idx, cfg, row, count, json_mode=True)
            if cfg.json_document:
                # The document is already immutable. Read its original bytes at write time.
                payload = None
            elif cfg.command == "hset":
                payload = {k: encode(row[k]) for k in cfg.columns}
            elif cfg.value:
                payload = encode(row[cfg.value])
            else:
                payload = encode(
                    row if cfg.json_whole else {k: row[k] for k in dict.fromkeys(cfg.keys + cfg.columns)}
                )
            out.write(json.dumps([key, payload], ensure_ascii=False) + "\n")
    if not count:
        raise ValueError("Empty input.")
    return count


async def write(path, mode, cfg, profile, directory, status):
    staged = directory / "literal.jsonl"
    count = await asyncio.to_thread(stage, path, mode, cfg, staged)
    status(phase="write", records=count, processed=0)
    dest = client(profile)
    try:
        start = last = time.monotonic()
        size = min(cfg.batch, cfg.rate or cfg.batch)
        with staged.open(encoding="utf-8") as f:
            async with dest.pipeline(transaction=False) as pipe:
                pending_bytes = 0
                for i, line in enumerate(f, 1):
                    key, value = json.loads(line)
                    if cfg.json_document:
                        value = await asyncio.to_thread(path.read_bytes)
                        if cfg.command == "json.set":
                            value = value.removeprefix(b"\xef\xbb\xbf")
                    if cfg.command == "json.set":
                        pipe.execute_command("JSON.SET", key, "$", value)
                    elif cfg.command == "set":
                        pipe.set(key, value)
                    else:
                        pipe.hset(key, mapping=value)
                    pending_bytes += len(line)
                    if i % size == 0 or i == count or pending_bytes >= 4 * 1024 * 1024:
                        await pipe.execute()
                        pending_bytes = 0
                        if i == count or time.monotonic() - last > 0.5:
                            status(processed=i)
                            last = time.monotonic()
                        if cfg.rate and i != count:
                            await asyncio.sleep(max(0, start + i / cfg.rate - time.monotonic()))
    except RedisError as exc:
        raise ValueError("Check target connectivity, authentication and command permissions.") from exc
    finally:
        await dest.aclose()
