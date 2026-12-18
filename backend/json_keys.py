"""Read-only key analysis for guided file imports. No sample values are persisted."""

import csv
import hashlib
import io
import sqlite3
from contextlib import closing

from . import import_sources as src, json_import as ji

ISSUE_LIMIT = 100


def csv_cell(value):
    text = str(value) if value is not None else ""
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\r", "\n", "\t")):
        return "'" + text
    return text


def write_csv_line(file, cells):
    buf = io.StringIO(newline="")
    csv.writer(buf).writerow(map(csv_cell, cells))
    file.write(buf.getvalue().encode("utf-8"))


def scan(path, mode, cfg, *, masked=True, export=None):
    if mode not in ("csv", "json", "jsonl"):
        raise ValueError("Select CSV, JSON or JSON Lines input.")
    json_mode = mode in ("json", "jsonl")
    cfg.validate_mapping(mode, saving=False)
    if export is not None:
        export.write(b"\xef\xbb\xbf")
        write_csv_line(export, ("row", "reason", "field", "first_row", "key_hash" if masked else "key"))

    fields = {name: {"name": ji.field_label(name), "missing": 0, "distinct": 0} for name in cfg.keys}
    issues = []
    result = dict(
        records=0,
        unique=0,
        duplicates=0,
        missing=0,
        substituted=0,
        blocked=0,
        issue_count=0,
        fields=list(fields.values()),
        issues=issues,
        masked=masked,
    )
    mapped = bool(cfg.row_in_key or cfg.keys or (cfg.json_document and cfg.prefix))
    candidates = {}

    def issue(number, reason, field="", first=None, key=None):
        result["issue_count"] += 1
        if len(issues) >= ISSUE_LIMIT and export is None:
            return
        if key and masked:
            key = hashlib.sha256(key.encode()).hexdigest()[:16]
        if len(issues) < ISSUE_LIMIT:
            issues.append(dict(row=number, reason=reason, field=field, first=first, key=key))
        if export is not None:
            write_csv_line(export, (number, reason, field, first, key))

    # Keep the full distinct-value sets on disk. Only candidates present in the
    # first row can be unique and complete across the entire input.
    with closing(sqlite3.connect("")) as db:
        db.execute("CREATE TABLE parts(name TEXT, value TEXT, PRIMARY KEY(name,value)) WITHOUT ROWID")
        db.execute("CREATE TABLE seen(k TEXT PRIMARY KEY, first_row INTEGER) WITHOUT ROWID")
        for number, row in enumerate(src.rows(path, mode, cfg), 1):
            if not isinstance(row, dict):
                raise ValueError(f"Expected JSON objects. · #{number}")
            result["records"] = number
            if number == 1:
                candidates = dict.fromkeys(
                    k
                    for k in row
                    if k.strip()
                    and not k.startswith("$")
                    and (k.startswith("#") if cfg.csv_indexed else json_mode or src.IDENT.fullmatch(k))
                )
                if json_mode:
                    # Do not recommend a fixed array index as a record identifier.
                    tree, _ = ji.field_tree([row])
                    nested = (
                        tuple(n["path"])
                        for n in tree
                        if len(n["path"]) > 1
                        and "example" in n
                        and "array" not in n["types"]
                        and all(
                            isinstance(k, str) and k.strip() and not k.startswith("$") for k in n["path"]
                        )
                    )
                    for i, field in enumerate(nested):
                        if i >= 64:
                            break
                        candidates[field] = None
                # Use separate internal identifiers even when a literal field's
                # spelling matches the label of a nested path.
                part_ids = {field: i for i, field in enumerate(dict.fromkeys((*fields, *candidates)))}
            for name in dict.fromkeys((*fields, *candidates)):
                value = ji.lookup(row, name)
                scalar = ji.key_part(value)
                if (
                    scalar is None
                    or len(scalar.encode()) > 1024
                    or (cfg.prefix + scalar).startswith("wb:dedup:")
                ):
                    candidates.pop(name, None)
                    if name not in fields:
                        continue
                part = ji.key_part(value, arrays=True)
                if part is None:
                    fields[name]["missing"] += 1
                elif db.execute(
                    "INSERT OR IGNORE INTO parts VALUES (?,?)", (part_ids[name], part)
                ).rowcount:
                    if name in fields:
                        fields[name]["distinct"] += 1
                else:
                    candidates.pop(name, None)

            blocked = False
            for name, problem in src.value_problems(cfg, row, json_mode=json_mode):
                issue(number, problem, name)
                blocked = True
            if mapped:
                try:
                    key, missing = cfg.resolve_key(row, number, json_mode=json_mode)
                except ValueError:
                    issue(number, "invalid_key")
                    result["blocked"] += 1
                    continue
                if missing:
                    result["missing"] += 1
                    if key is None:
                        blocked = True
                    else:
                        result["substituted"] += 1
                    for name in missing:
                        issue(number, "missing" if key is None else "substituted", name)
                if key is not None:
                    if db.execute("INSERT OR IGNORE INTO seen VALUES (?,?)", (key, number)).rowcount:
                        result["unique"] += 1
                    else:
                        first = db.execute("SELECT first_row FROM seen WHERE k=?", (key,)).fetchone()[0]
                        result["duplicates"] += 1
                        issue(
                            number,
                            "duplicate",
                            " + ".join(ji.field_label(k) for k in cfg.keys),
                            first=first,
                            key=key,
                        )
                        blocked |= cfg.json_duplicates == "error"
            result["blocked"] += int(blocked)
    if not result["records"]:
        raise ValueError("Empty input.")
    result["suggested_key"] = ji.preferred(candidates)
    result["valid"] = mapped and not result["blocked"]
    if export is not None:
        export.seek(0)
    return result
