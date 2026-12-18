"""JSON import. Treat property names as data, never as SQL, SpEL or CLI options."""

import asyncio
import json
import re
import sqlite3
import time
from collections import deque
from contextlib import closing

import ijson
from redis.exceptions import RedisError

from .ingest import client

MAX_PATH_DEPTH = 32
TREE_LIMIT = 1024
TREE_BYTES = 256 * 1024
ARRAY_SAMPLE = 3


def validate_path(path):
    if (
        not 2 <= len(path) <= MAX_PATH_DEPTH
        or not isinstance(path[0], str)
        or any(isinstance(part, int) and part < 0 for part in path)
    ):
        raise ValueError("Invalid nested JSON field path.")


def field_label(field):
    if isinstance(field, str):
        if not any(ch in field for ch in ".[]"):
            return field
        field = (field,)
    return "$" + "".join(
        "." + part
        if isinstance(part, str) and re.fullmatch(r"[A-Za-z_]\w*", part, re.ASCII)
        else "[" + json.dumps(part, ensure_ascii=False) + "]"
        for part in field
    )


def lookup(row, field):
    if isinstance(field, str):
        return row.get(field)
    value = row
    for part in field:
        if isinstance(part, str) and isinstance(value, dict):
            value = value.get(part)
        elif isinstance(part, int) and isinstance(value, list) and 0 <= part < len(value):
            value = value[part]
        else:
            return None
    return value


def project(row, cfg):
    # A nested key selector must not implicitly copy all of its siblings.
    fields = [name for name in cfg.keys if isinstance(name, str)] + cfg.columns
    return {k: row[k] for k in dict.fromkeys(fields) if k in row}


def field_error(message, field, row=None):
    # Return the field, never its value. The translation layer preserves the suffix.
    name = json.dumps(
        (field if isinstance(field, str) else field_label(field))[:120], ensure_ascii=False
    )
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


def key_part(value, *, arrays=False):
    if arrays and isinstance(value, list):
        return str(len(value))
    if isinstance(value, bool) or not isinstance(value, (str, int)) or not str(value).strip():
        return None
    return str(value)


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
    return preferred(candidates)


def preferred(candidates):
    def leaf(field):
        return (field if isinstance(field, str) else str(field[-1])).lower()

    for label in ("id", "serialnumber", "uuid", "bom-ref", "_id", "ref", "key"):
        for field in candidates:
            if leaf(field) == label:
                return field
    return next(
        (k for k in candidates if leaf(k) not in {"bomformat", "specversion", "version", "type"}), None
    )


def field_tree(samples):
    """Bound the preview independently of the input size and compacted table rows."""
    fields = {}
    queue = deque(((), sample, i) for i, sample in enumerate(samples))
    remaining = TREE_BYTES
    limited = False
    while queue:
        parent, value, i = queue.popleft()
        if len(parent) >= MAX_PATH_DEPTH:
            limited |= bool(value)
            continue
        if isinstance(value, list):
            limited |= len(value) > ARRAY_SAMPLE
            entries = enumerate(value[:ARRAY_SAMPLE])
        else:
            entries = value.items()
        for name, child in entries:
            path = (*parent, name)
            if path not in fields:
                node = {"path": list(path), "types": []}
                if i == 0:
                    part = key_part(child, arrays=True)
                    if part is not None:
                        node["example"] = part if len(part) <= 160 else part[:160] + "…"
                remaining -= len(json.dumps(node, ensure_ascii=False).encode()) + 48
                if remaining < 0 or len(fields) >= TREE_LIMIT:
                    return list(fields.values()), True
                fields[path] = node
            node = fields[path]
            if isinstance(child, dict):
                kind = "object"
            elif isinstance(child, list):
                kind = "array"
            else:
                kind = {str: "string", int: "integer", bool: "boolean", type(None): "null"}.get(
                    type(child), "number"
                )
            if kind not in node["types"]:
                node["types"].append(kind)
            if isinstance(child, (dict, list)) and child:
                queue.append((path, child, i))
    return list(fields.values()), limited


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
    tree, tree_limited = field_tree(samples)
    return {
        "field_tree": tree,
        "tree_limited": tree_limited,
        "array_sample": ARRAY_SAMPLE,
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
    if mode == "csv" and cfg.csv_indexed:
        return True
    # Row metadata is derived from the record position, never injected into
    # RIOTX's field expression language or mixed into the original input.
    if mode in ("csv", "json", "jsonl") and (cfg.row_in_key or cfg.row_in_value):
        return True
    return mode in ("json", "jsonl") and (
        cfg.json_whole
        or cfg.json_document
        or bool(cfg.json_path)
        or any(isinstance(k, tuple) for k in cfg.keys)
        or bool(source and source.get("array_key"))
        or cfg.json_duplicates != "error"
        or cfg.json_missing != "error"
        or any(not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,127}", k) for k in cfg.keys + cfg.columns)
    )


def encode(value):
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def payload_for_row(cfg, row, number):
    if cfg.csv_indexed:
        from .csv_fields import payload

        return payload(cfg, row, number)
    if cfg.json_document and not cfg.row_in_value:
        # Write the immutable document's original bytes, including whitespace.
        return None
    if cfg.command == "hset":
        fields = {k: encode(row[k]) for k in cfg.columns}
        if cfg.row_in_value:
            fields[cfg.row_field] = str(number)
        return fields
    if cfg.value and not cfg.row_in_value:
        return encode(row[cfg.value])
    if cfg.json_whole or cfg.json_document:
        fields = dict(row)
    elif cfg.value:
        fields = {cfg.value: row[cfg.value]}
    else:
        fields = project(row, cfg)
    if cfg.row_in_value:
        fields[cfg.row_field] = number
    return encode(fields)


def stage(path, mode, cfg, target, stats=None):
    """Check all keys before the first write. Store only data in a private run directory."""
    from .import_sources import rows, check_row

    count = 0
    replaced = 0
    last_wins = cfg.json_duplicates == "overwrite"
    with closing(sqlite3.connect("")) as idx, target.open("x", encoding="utf-8") as out:
        idx.execute("CREATE TABLE seen(k TEXT PRIMARY KEY)")
        if last_wins:
            idx.execute("CREATE TABLE winners(k TEXT PRIMARY KEY, position INTEGER, line TEXT)")
        for count, row in enumerate(rows(path, mode, cfg), 1):
            if not isinstance(row, dict):
                raise ValueError(f"Expected JSON objects. · #{count}")
            key = check_row(idx, cfg, row, count, json_mode=mode in ("json", "jsonl"))
            if cfg.json_missing != "error" and any(
                key_part(lookup(row, k), arrays=True) is None for k in cfg.keys
            ):
                replaced += 1
            if key is None:
                continue
            payload = payload_for_row(cfg, row, count)
            line = json.dumps([key, payload], ensure_ascii=False) + "\n"
            if last_wins:
                idx.execute("INSERT OR REPLACE INTO winners VALUES (?,?,?)", (key, count, line))
            else:
                out.write(line)
        if last_wins:
            for (line,) in idx.execute("SELECT line FROM winners ORDER BY position"):
                out.write(line)
        unique = idx.execute("SELECT COUNT(*) FROM seen").fetchone()[0]
    if not count:
        raise ValueError("Empty input.")
    if stats is not None:
        stats["input_records"] = count
        if count != unique:
            stats["overwritten" if last_wins else "skipped"] = count - unique
        if replaced:
            stats["substituted"] = replaced
    return unique


async def write(path, mode, cfg, profile, directory, status):
    staged = directory / "literal.jsonl"
    stats = {}
    count = await asyncio.to_thread(stage, path, mode, cfg, staged, stats)
    status(phase="write", records=count, processed=0, **stats)
    await write_staged(staged, count, cfg, profile, status, path)


async def write_staged(staged, count, cfg, profile, status, path=None):
    """Flush validated keys and literal payloads from the private run directory."""
    dest = client(profile)
    try:
        start = last = time.monotonic()
        size = min(cfg.batch, cfg.rate or cfg.batch)
        with staged.open(encoding="utf-8") as f:
            async with dest.pipeline(transaction=False) as pipe:
                pending_bytes = 0
                for i, line in enumerate(f, 1):
                    key, value = json.loads(line)
                    if cfg.json_document and not cfg.row_in_value:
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
