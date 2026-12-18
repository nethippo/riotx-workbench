import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend import db_values as db
from backend import import_sources as src


class DatabaseMappingTests(unittest.TestCase):
    def test_alternate_database_is_scoped_to_the_same_server(self):
        for product in ("postgresql", "mysql"):
            url = f"jdbc:{product}://example.test:5432/postgres"
            profile = dict(product=product, url=url, connector={"tls": True})
            self.assertEqual(src.jdbc_url(profile, "other-db").split("?")[0],
                             url.replace("/postgres", "/other-db"))
            self.assertEqual(profile["url"], url)
            self.assertEqual(src.jdbc_url(profile).split("?")[0], url)
            for invalid in ("db?tls=0", "db/another", "db@host", "db#test"):
                with self.assertRaises(ValueError):
                    src.jdbc_url(profile, invalid)

    def test_db_options_are_limited_to_the_selected_values_and_source(self):
        with self.assertRaises(ValueError):
            src.Config(db_name="other").validate_mapping("sqlite", False)
        cfg = src.Config(columns=["a"], db_types={"b": "integer"})
        with self.assertRaises(ValueError):
            cfg.validate_mapping("jdbc", False)
        with self.assertRaises(ValueError):
            src.Config(columns=["b"], db_types={"b": "integer"}).validate_mapping("csv", False)

    def test_declared_types(self):
        for sql, expected in {"int8": "integer", "FLOAT4": "number", "double precision": "number",
                              "BIT(1)": "boolean", "bool": "boolean", "JSONB": "json",
                              "NUMERIC(22,5)": "string", "DECIMAL": "string", "DATE": "string",
                              "varchar(4)": "string", "": "string"}.items():
            self.assertEqual(src.suggested_type(sql), expected, sql)

    def test_protected_values_and_hash_encodings(self):
        cfg = src.Config(command="hset", columns=["amount", "active", "obj", "note"],
                         db_types={"amount": "string", "active": "boolean", "obj": "json"})
        value = db.payload(dict(amount="999999999999999999.2400", active="f",
                                obj='{"a": 3}', note=None), cfg, 1)
        self.assertEqual(value, dict(amount="999999999999999999.2400", active="false",
                                     obj='{"a":3}', note="null"))
        for bad, kind in [('{"a":1,"a":2}', 'json'), ('NaN', 'number'), ('private', 'integer')]:
            with self.assertRaisesRegex(ValueError, r"test.*#7") as error:
                db.convert(bad, kind, "test", 7)
            self.assertNotIn(bad, str(error.exception))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "sample.db"
        with closing(sqlite3.connect(self.path)) as con:
            con.executescript("""
                CREATE TABLE Pair (b INTEGER, a INTEGER, enabled BOOLEAN, doc JSON,
                                   qty INTEGER, PRIMARY KEY (a,b));
                INSERT INTO Pair VALUES (4,3,1,'{"name":"sample"}',10);
            """)

    def test_sqlite_metadata_key_order_and_typed_staging(self):
        cfg = src.Config(table="Pair", command="json.set", keys=["a", "b"],
                         columns=["enabled", "doc", "qty"],
                         db_types={"enabled": "boolean", "doc": "json", "qty": "integer"})
        meta = src.sqlite_info(self.path, cfg, metadata_only=True)
        self.assertNotIn("rows", meta)
        self.assertEqual(meta["keys"], ["a", "b"])
        self.assertEqual(meta["suggested_types"]["enabled"], "boolean")
        self.assertEqual(src.Config(table="Pair", prefix="legacy:").prefix, "legacy:")
        output = self.root / "staged"
        before = self.path.read_bytes()
        self.assertEqual(db.stage_sqlite(self.path, cfg, output), 1)
        key, value = json.loads(output.read_text())
        self.assertEqual(key, "db:Pair:3:4")
        self.assertEqual(json.loads(value), dict(enabled=True, doc={"name": "sample"}, qty=10))
        self.assertEqual(self.path.read_bytes(), before)

    def test_staging_rejects_duplicates_and_invalid_values_outside_preview(self):
        with closing(sqlite3.connect(self.path)) as con:
            con.executemany("INSERT INTO Pair VALUES(4,?,1,NULL,?)",
                            [(i, i) for i in range(4, 23)] + [(23, "bad")])
            con.commit()
        cfg = src.Config(table="Pair", keys=["a"], columns=["qty"], db_types={"qty": "integer"})
        db.validate_sample(src.sqlite_info(self.path, cfg), cfg)
        with self.assertRaisesRegex(ValueError, "qty.*#21"):
            db.stage_sqlite(self.path, cfg, self.root / "invalid")
        cfg.keys = ["b"]
        with self.assertRaisesRegex(ValueError, "Duplicate input key"):
            db.stage_sqlite(self.path, cfg, self.root / "duplicates")
