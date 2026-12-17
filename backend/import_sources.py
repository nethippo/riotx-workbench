"""Typed sources for the guided import wizard. No user-supplied SQL or CLI switches."""

import asyncio
import csv
import itertools
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from typing import Literal

import ijson
from pydantic import BaseModel, ConfigDict, Field
from . import json_import as ji

JDBC = {"postgresql", "mysql"}
MODES = {
    "csv": "file-import",
    "json": "file-import",
    "jsonl": "file-import",
    "sqlite": "db-import",
    "jdbc": "db-import",
    "rdb": "redis-import",
    "stream_file": "stream-import",
    "redis": "redis-import",
    "redis_stream": "stream-import",
}
FILES = {"csv", "json", "jsonl", "sqlite", "rdb", "stream_file"}
JAVA = ["java", "-Xmx192m", "-cp", "/app/reactive-adapter:/opt/riotx/lib/*"]
IDENT = re.compile(r"[^\W\d]\w{0,127}\Z")
PREFIX = re.compile(r"[\w.:/-]*\Z")
DB_ERRORS = {
    "connect": "Database connection failed. Check host, port and database.",
    "auth": "Database authentication failed.",
    "permission": "The database user cannot read the selected columns.",
    "schema": "Table or column unavailable. Refresh the catalog.",
    "timeout": "Database query timed out.",
    "tls": "Database TLS verification failed.",
}


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    delimiter: Literal[",", ";", "\t", "|"] = ","
    encoding: Literal["utf-8-sig", "cp949", "latin-1"] = "utf-8-sig"
    header: bool = True
    skip: int = Field(0, ge=0, le=1000000)
    names: list[str] = Field(default_factory=list, max_length=256)
    namespace: str = ""
    table: str = ""
    start: int | None = None
    end: int | None = None
    count_rows: bool = False
    columns: list[str] = Field(default_factory=list, max_length=256)
    keys: list[str] = Field(default_factory=list, max_length=20)
    prefix: str = Field("record:", max_length=150)
    value: str = ""
    command: Literal["hset", "set", "json.set"] = "hset"
    fetch: int = Field(500, ge=1, le=10000)
    batch: int = Field(50, ge=1, le=5000)
    rate: int = Field(0, ge=0, le=10000000)
    timeout: int = Field(120, ge=1, le=3600)
    stream: str = Field("", max_length=256)
    stream_format: Literal["json", "jsonl", "csv", "xrange"] = "jsonl"
    preserve: bool = True
    offset: str = "0-0"
    database: int = Field(0, ge=0, le=65535)
    pattern: str = Field("*", min_length=1, max_length=256)
    datatype: Literal["", "string", "hash", "list", "set", "zset", "stream"] = ""
    replace: bool = False
    allow_update: bool = False
    json_document: bool = False
    json_whole: bool = False
    json_path: list[str] = Field(default_factory=list, max_length=16)

    def validate_mapping(self, mode, saving=True):
        if mode == "jdbc" and self.table and not self.namespace:
            raise ValueError(DB_ERRORS["schema"])
        if mode == "sqlite" and self.namespace:
            raise ValueError(DB_ERRORS["schema"])
        is_json = mode in ("json", "jsonl")
        if (self.json_document or self.json_path) and mode != "json" or self.json_whole and not is_json:
            raise ValueError("Select JSON input for this mapping.")
        if self.json_document and self.json_path:
            raise ValueError("Choose a document or an array.")
        if self.json_document or self.json_whole:
            if self.command == "hset" or self.value:
                raise ValueError("Nested values require SET or JSON.SET.")
        for group in (self.names, self.keys, self.columns):
            seen = set()
            for name in group:
                if name in seen:
                    raise ji.field_error("Duplicate mapping field", name)
                if (not is_json or group is self.names) and not IDENT.fullmatch(name):
                    raise ji.field_error(
                        "Use distinct column names with letters, digits or underscores.", name
                    )
                seen.add(name)
        for name in (self.table, self.namespace, "" if is_json else self.value):
            if name and not IDENT.fullmatch(name):
                raise ji.field_error("Invalid database or column name.", name)
        if not PREFIX.fullmatch(self.prefix) or self.prefix.startswith(("-", "wb:dedup:")):
            raise ValueError("Invalid key prefix")
        if self.stream and (
            not PREFIX.fullmatch(self.stream) or self.stream.startswith(("-", "wb:dedup:"))
        ):
            raise ValueError("Invalid stream key.")
        if not re.fullmatch(r"\d{1,20}(-\d{1,20})?", self.offset) or "\x00" in self.pattern:
            raise ValueError("Invalid stream offset or key pattern.")
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError("The end of the range must be greater than the start.")
        if self.value and (self.command != "set" or self.value not in self.columns):
            raise ValueError("Select a field for the string value.")
        if not saving:
            return
        if mode in ("sqlite", "jdbc") and not self.table:
            raise ValueError("Select a table.")
        if mode == "redis" and self.datatype not in ("string", "hash"):
            raise ValueError("Choose String or Hash for direct Redis import.")
        if mode in ("redis", "redis_stream") and not self.allow_update:
            raise ValueError("Confirm the update policy before saving.")
        if mode == "redis_stream" and not self.keys:
            raise ValueError("Select key and value fields.")
        if mode == "redis_stream" and not self.stream:
            raise ValueError("Enter the stream key.")
        if mode not in ("stream_file", "redis", "redis_stream", "rdb"):
            if self.json_document and not self.keys and not self.prefix:
                raise ValueError("Enter a Redis key for this document.")
            if (not self.keys and not self.json_document) or (
                not self.columns and not (self.json_document or self.json_whole)
            ):
                raise ValueError("Select key and value fields.")
            if not self.allow_update:
                raise ValueError("Confirm the update policy before saving.")

    @property
    def template(self):
        return self.prefix + ":".join("#{" + key + "}" for key in self.keys)

    def key(self, row, index=None, *, json_mode=False):
        parts = []
        for name in self.keys:
            value = row.get(name)
            if json_mode and isinstance(value, list):
                value = len(value)
            if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).strip():
                raise ji.field_error("Missing or invalid key field.", name, index)
            parts.append(str(value))
        key = self.prefix + ":".join(parts)
        if key.startswith("wb:dedup:") or len(key.encode()) > 4096:
            raise ValueError("Invalid key prefix")
        return key


def jdbc_url(p):
    product = p["product"]
    match = re.fullmatch(
        "jdbc:" + product + r"://([a-zA-Z0-9.-]+)(?::([0-9]{1,5}))?/([a-zA-Z0-9_-]+)", p["url"]
    )
    opts = p.get("connector", {})
    if (
        product not in JDBC
        or not match
        or not 0 < int(match[2] or 1) < 65536
        or set(opts) - {"tls", "ca"}
    ):
        raise ValueError("Enter a database host, port and database without credentials or options.")
    tls = opts.get("tls", True)
    if type(tls) != bool or not isinstance(opts.get("ca", ""), str):
        raise ValueError("Invalid database TLS settings.")
    ca = opts.get("ca", "")
    if ca and ((not tls and product != "mysql") or not re.fullmatch(r"[\w-]{1,80}", ca)):
        raise ValueError("Invalid database TLS settings.")
    if product == "mysql":
        flags = (
            "sslMode="
            + ("VERIFY_IDENTITY" if tls else "DISABLED")
            + "&useCursorFetch=true&connectTimeout=6000&allowLoadLocalInfile=false"
        )
        if ca and not tls:
            flags += "&serverRSAPublicKeyFile=/certs/" + ca + ".pem"
        elif ca:
            flags += (
                "&trustCertificateKeyStoreUrl=file:/certs/"
                + ca
                + ".jks&trustCertificateKeyStoreType=JKS"
            )
    else:
        flags = "sslmode=" + ("verify-full" if tls else "disable") + "&connectTimeout=6"
        if ca:
            flags += "&sslrootcert=/certs/" + ca + ".pem"
    return p["url"] + "?" + flags


def db_env(p):
    return {"RIOT_JDBC_USER": p.get("username", "") or "", "RIOT_JDBC_PASS": p.get("password", "") or ""}


async def catalog(p, cfg, action="catalog", query=""):
    env = {
        "LANG": "C.UTF-8",
        "PATH": os.environ["PATH"],
        "WB_URL": jdbc_url(p),
        "WB_PRODUCT": p["product"],
        "WB_SCHEMA": cfg.namespace,
        "WB_TABLE": cfg.table,
        "WB_ACTION": action,
        "WB_QUERY": query,
        "WB_COUNT": "1" if cfg.count_rows else "0",
        **db_env(p),
    }
    proc = await asyncio.create_subprocess_exec(
        *JAVA,
        "ImportCatalog",
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        try:
            output, _ = await asyncio.wait_for(proc.communicate(), 25)
            result = json.loads(output)
        except (asyncio.TimeoutError, ValueError) as exc:
            raise ValueError(
                DB_ERRORS["timeout" if isinstance(exc, asyncio.TimeoutError) else "connect"]
            ) from exc
        if "error" in result:
            raise ValueError(DB_ERRORS[result["error"]])
        return result
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


def select_query(cfg, meta, product):
    cfg.validate_mapping("sqlite" if product == "sqlite" else "jdbc", False)
    names = list(dict.fromkeys(cfg.keys + cfg.columns)) or meta["columns"][:64]
    if not names or not set(names) <= set(meta["columns"]) or any(not IDENT.fullmatch(k) for k in names):
        raise ValueError(DB_ERRORS["schema"])
    quote = "`" if product == "mysql" else '"'

    def q(k):
        return quote + k + quote

    table = q(cfg.table)
    if product != "sqlite":
        if not cfg.namespace:
            raise ValueError(DB_ERRORS["schema"])
        table = q(cfg.namespace) + "." + table
    sql = "SELECT " + ",".join(map(q, names)) + " FROM " + table
    if cfg.start is not None or cfg.end is not None:
        if len(meta["keys"]) != 1 or not IDENT.fullmatch(meta["keys"][0]):
            raise ValueError("A single primary key is required for range queries.")
        col = q(meta["keys"][0])
        sql += " WHERE " + " AND ".join(
            f"{col} {op} {n}" for op, n in [(">=", cfg.start), ("<", cfg.end)] if n is not None
        )
    return sql


def sqlite_info(path, cfg, execute=False):
    with path.open("rb") as f:
        if f.read(16) != b"SQLite format 3\0":
            raise ValueError("Upload a standalone SQLite 3 backup.")
    deadline = time.monotonic() + 20
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as con:
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("PRAGMA query_only=ON")
        con.set_progress_handler(lambda: time.monotonic() > deadline, 10000)
        con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8 * 1024 * 1024)
        tables = [
            r[1]
            for r in con.execute("PRAGMA table_list")
            if r[0] == "main" and r[2] == "table" and not r[1].startswith("sqlite_")
        ]
        if not cfg.table:
            return {"tables": [{"schema": "", "table": t} for t in tables]}
        if cfg.table not in tables:
            raise ValueError(DB_ERRORS["schema"])
        info = list(con.execute("SELECT name,pk,type FROM pragma_table_info(?)", (cfg.table,)))
        meta = {
            "columns": [r[0] for r in info],
            "keys": [r[0] for r in sorted(info, key=lambda x: x[1]) if r[1]],
        }
        sql = select_query(cfg, meta, "sqlite")
        cur = con.execute(sql)
        fields = [d[0] for d in cur.description]
        meta["rows"] = []
        with closing(sqlite3.connect("")) as idx:
            idx.execute("CREATE TABLE seen(k TEXT PRIMARY KEY)")
            for i, record in enumerate(cur if execute else cur.fetchmany(20), 1):
                row = dict(zip(fields, record))
                if any(isinstance(v, bytes) for v in record):
                    raise ValueError("Binary columns must be excluded.")
                if execute:
                    check_row(idx, cfg, row, i)
                if i <= 20:
                    meta["rows"].append(row)
            meta["records"] = con.execute("SELECT COUNT(*) FROM (" + sql + ")").fetchone()[0]
        return meta


def json_records(f):
    """Read one top-level object or one array element at a time."""
    parser = ijson.parse(f, use_float=True)
    first = next(parser, None)
    if not first:
        raise ValueError("Empty input.")
    if first[1] == "start_array":
        yield from ijson.items(parser, "item", map_type=ji.UniqueObject)
    elif first[1] == "start_map":
        yield from ijson.items(itertools.chain([first], parser), "", map_type=ji.UniqueObject)
    else:
        raise ValueError("Expected JSON objects.")


def rows(path, fmt, cfg):
    if fmt == "csv":
        with path.open(encoding=cfg.encoding, newline="") as f:
            for _ in range(cfg.skip):
                next(f, None)
            reader = csv.reader(f, delimiter=cfg.delimiter, strict=True)
            names = next(reader, []) if cfg.header else cfg.names
            if not names or len(set(names)) != len(names) or not all(names):
                raise ValueError("CSV requires distinct column names.")
            for row in reader:
                if not row:
                    continue
                if len(row) != len(names):
                    raise ValueError(f"CSV column mismatch · {reader.line_num}")
                yield dict(zip(names, row))
        return
    if fmt == "json" and cfg.json_document:
        doc = ji.read_document(path)
        if not isinstance(doc, (dict, list)):
            raise ValueError("Expected JSON objects.")
        # A root array has no selectable key fields. Its fixed key is the prefix.
        yield doc if isinstance(doc, dict) else {}
        return
    with path.open("rb") as f:
        if f.read(3) != b"\xef\xbb\xbf":
            f.seek(0)
        if fmt == "json" and cfg.json_path:
            yield from ji.array_items(f, cfg.json_path)
        elif fmt == "jsonl":
            for i, line in enumerate(f, 1):
                if line.strip():
                    try:
                        yield json.loads(
                            line, object_pairs_hook=ji.unique_pairs, parse_constant=ji.reject_constant
                        )
                    except json.JSONDecodeError as exc:
                        raise ValueError(f"Invalid JSONL · {i}") from exc
        else:
            yield from json_records(f)


def check_row(idx, cfg, row, i, json_mode=False):
    if not isinstance(row, dict):
        raise ValueError(f"Expected JSON objects. · #{i}")
    if not (json_mode and (cfg.json_document or cfg.json_whole)):
        for name in cfg.columns:
            if name not in row:
                raise ji.field_error("Missing value field", name, i)
            if cfg.command == "hset" and isinstance(row[name], (dict, list)):
                raise ji.field_error("Nested values require SET or JSON.SET.", name, i)
    key = cfg.key(row, i, json_mode=json_mode)
    try:
        idx.execute("INSERT INTO seen VALUES (?)", (key,))
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"Duplicate input key · {i}") from exc
    return key


def file_rows(path, cfg, fmt, output=None, inspect=False, validate=False):
    samples = []
    count = 0
    json_mode = fmt in ("json", "jsonl")
    array_key = False
    with closing(sqlite3.connect("")) as idx:
        idx.execute("CREATE TABLE seen(k TEXT PRIMARY KEY)")
        for count, row in enumerate(rows(path, fmt, cfg), 1):
            if not isinstance(row, dict):
                raise ValueError("Expected JSON objects.")
            # The native template interpolates raw values. Detect arrays even past the preview.
            if inspect and json_mode and not array_key:
                array_key = any(isinstance(row.get(k), list) for k in cfg.keys)
            if output or validate:
                check_row(idx, cfg, row, count, json_mode)
            if output:
                payload = (
                    row
                    if cfg.json_whole or cfg.json_document
                    else {k: row[k] for k in dict.fromkeys(cfg.keys + cfg.columns)}
                )
                output.write(json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n")
            if count <= 20:
                samples.append(row)
            if count == 20 and not inspect and not output:
                break
    if not count:
        raise ValueError("Empty input.")
    columns = list(samples[0])
    extra = {}
    if json_mode and inspect:
        extra["array_key"] = array_key
    elif json_mode and not output:
        columns = list(dict.fromkeys(k for row in samples for k in row))
        extra = ji.extra_preview(path, fmt, cfg, samples, columns)
    return {
        **extra,
        "rows": samples,
        "columns": columns,
        "keys": [],
        "records": count if inspect or output else None,
    }
