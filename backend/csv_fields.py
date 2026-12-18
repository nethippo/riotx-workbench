"""Position-based CSV references. Input names never become expressions."""

import json
import math
import re
from collections import Counter
from typing import Literal

from . import json_import as ji

IDENT = re.compile(r"[^\W\d]\w{0,127}\Z")
REFERENCE = re.compile(r"[#@][1-9][0-9]*\Z")
INTEGER = re.compile(r"-?[0-9]+\Z")
NUMBER = re.compile(r"-?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
BOOLEAN = {"true": True, "false": False, "yes": True, "no": False, "1": True, "0": False}
DataType = Literal["string", "integer", "number", "boolean", "json"]
ERRORS = {
    "invalid_integer": "Expected a signed 64-bit integer.",
    "invalid_number": "Expected a finite number.",
    "invalid_boolean": "Expected true, false, yes, no, 1 or 0.",
    "invalid_json": "Expected a JSON object or array.",
}


def convert(raw, kind):
    if kind == "string":
        return raw
    value = raw.strip()
    if kind == "integer" and INTEGER.fullmatch(value):
        result = int(value)
        if -(2**63) <= result < 2**63:
            return result
    elif kind == "number" and NUMBER.fullmatch(value):
        result = float(value)
        if math.isfinite(result):
            return result
    elif kind == "boolean" and value.lower() in BOOLEAN:
        return BOOLEAN[value.lower()]
    elif kind == "json" and value.startswith(("[", "{")):
        obj = json.loads(value, object_pairs_hook=ji.unique_pairs, parse_constant=ji.reject_constant)
        ji.encode(obj).encode("utf-8")  # reject overflows and isolated surrogate escapes
        return obj
    raise ValueError("Invalid CSV value type.")


def suggest(values):
    if any(not v.strip() or re.match(r"-?0[0-9]", v.strip()) for v in values):
        return "string"
    # Do not recommend silently rounding an out-of-range integer to a float.
    if any(INTEGER.fullmatch(v.strip()) and len(v.strip().lstrip("-")) >= 19 for v in values):
        return "string"
    for kind in ("integer", "number", "boolean", "json"):
        try:
            for v in values:
                convert(v, kind)
            return kind
        except (ValueError, OverflowError, RecursionError):
            continue
    return "string"


def validate(cfg, mode):
    if mode != "csv" or not cfg.csv_indexed:
        if cfg.csv_indexed or cfg.csv_types:
            raise ValueError("Column positions and types require indexed CSV input.")
        return
    for field in (*cfg.keys, *cfg.columns):
        if not isinstance(field, str) or not (IDENT.fullmatch(field) or REFERENCE.fullmatch(field)):
            raise ValueError("Choose a valid column name or use its position.")
    if any(k not in cfg.columns or k.startswith("@") for k in cfg.csv_types):
        raise ValueError("Choose a data type only for selected CSV cells.")


def layout(names):
    """Keep unambiguous original output names, reserving them before generating any."""
    counts = Counter(names)
    reserved = {n for n in names if n.strip() and counts[n] == 1}

    def unique(base):
        field = base
        suffix = 2
        while field in reserved:
            field = f"{base}_{suffix}"
            suffix += 1
        reserved.add(field)
        return field

    result = []
    for i, name in enumerate(names, 1):
        valid = bool(name.strip() and counts[name] == 1)
        result.append(
            dict(
                index=i,
                name=name,
                field=name if valid else unique(f"column_{i}"),
                number_field=unique(f"column_index_{i}"),
                by_name=valid and bool(IDENT.fullmatch(name)),
            )
        )
    return result


class Row(dict):
    """Raw cell text is used for keys even when the output type changes."""


def indexed_rows(reader, cfg):
    names = next(reader, []) if cfg.header else cfg.names
    columns = None
    for raw in reader:
        if not raw:
            continue
        if columns is None:
            if not cfg.header and not names:
                names = [""] * len(raw)
            columns = layout(names)
            bindings = {}
            for col in columns:
                i = col["index"]
                bindings[f"#{i}"] = (i, col["field"])
                bindings[f"@{i}"] = (i, col["number_field"])
                if col["by_name"]:
                    bindings[col["name"]] = (i, col["field"])
            for group in (cfg.keys, cfg.columns):
                selected = set()
                for ref in group:
                    if ref not in bindings:
                        raise ji.field_error(
                            "CSV column not found. Check the header and positions.", ref
                        )
                    if bindings[ref] in selected:
                        raise ji.field_error("Duplicate mapping field", ref)
                    selected.add(bindings[ref])
            aliases = {
                ref: bindings[ref][0] for ref in (*cfg.keys, *cfg.columns) if not ref.startswith("#")
            }
            occupied = set(names) | {bindings[k][1] for k in cfg.columns}
        if len(raw) != len(names):
            raise ValueError(f"CSV column mismatch · {reader.line_num}")
        row = Row((f"#{i}", cell) for i, cell in enumerate(raw, 1))
        row.columns = columns
        row.bindings = bindings
        row.occupied = occupied
        for ref, i in aliases.items():
            row[ref] = i if ref.startswith("@") else raw[i - 1]
        yield row


def preview(samples):
    columns = []
    for col in samples[0].columns:
        ref = f"#{col['index']}"
        values = [row[ref] for row in samples]
        examples = {}
        for kind in ("string", "integer", "number", "boolean", "json"):
            try:
                value = convert(values[0], kind)
                text = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                examples[kind] = text if len(text) <= 90 else text[:90] + "…"
            except (ValueError, OverflowError, RecursionError):
                pass
        columns.append({**col, "suggested_type": suggest(values), "examples": examples})
    return columns


def selected(cfg):
    return [cfg.value] if cfg.value else cfg.columns


def problems(cfg, row):
    if cfg.row_in_value and cfg.row_field in row.occupied:
        yield cfg.row_field, "row_collision"
    for ref in selected(cfg):
        kind = cfg.csv_types.get(ref, "string")
        if kind == "string":
            continue
        try:
            convert(row[ref], kind)
        except (ValueError, OverflowError, RecursionError):
            i, field = row.bindings[ref]
            yield f"#{i} · {field}", "invalid_" + kind


def payload(cfg, row, number):
    values = {}
    for ref in selected(cfg):
        output = row.bindings[ref][1]
        values[output] = convert(row[ref], cfg.csv_types.get(ref, "string"))
    if cfg.row_in_value:
        values[cfg.row_field] = number
    if cfg.command == "hset":
        return {field: ji.encode(value) for field, value in values.items()}
    if cfg.value and not cfg.row_in_value:
        return ji.encode(next(iter(values.values())))
    return ji.encode(values)
