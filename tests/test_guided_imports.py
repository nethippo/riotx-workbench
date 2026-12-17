import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend import import_runner as runner, import_sources as src, import_special as special
from backend.main import Profile


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "input"
        self.cfg = src.Config(columns=["name"], keys=["id"], allow_update=True)
        self.target = {
            "product": "enterprise",
            "url": "redis://target:12000",
            "password": "target-private",
        }
        self.source = {
            "product": "postgresql",
            "url": "jdbc:postgresql://db:5432/sales",
            "password": "source-private",
        }

    def test_json_object_array_and_lines(self):
        for fmt, text in [
            ("json", '{"id":1,"name":"가"}'),
            ("json", '[{"id":1,"name":"가"}]'),
            ("jsonl", '\n{"id":1,"name":"가"}\n'),
        ]:
            self.path.write_text(text)
            out = io.StringIO()
            result = src.file_rows(self.path, self.cfg, fmt, out)
            self.assertEqual(result["records"], 1)
            self.assertEqual(json.loads(out.getvalue()), {"id": 1, "name": "가"})

    def test_csv_headerless_bom_and_empty_key(self):
        self.path.write_text('\ufeffskip\r\n1;"A; B"\r\n')
        cfg = src.Config(
            header=False, delimiter=";", names=["id", "name"], skip=1, keys=["id"], columns=["name"]
        )
        self.assertEqual(src.file_rows(self.path, cfg, "csv")["rows"][0]["name"], "A; B")
        self.path.write_text("id,name\n,Missing\n")
        with self.assertRaisesRegex(ValueError, "key field"):
            src.file_rows(self.path, self.cfg, "csv", io.StringIO())

    def test_source_duplicates_block_before_native_execution(self):
        self.path.write_text("id,name\n1,First\n1,Second\n")
        with self.assertRaisesRegex(ValueError, "Duplicate input key"):
            src.file_rows(self.path, self.cfg, "csv", io.StringIO())

    def test_sqlite_read_only_table_range_and_schema(self):
        c = sqlite3.connect(self.path)
        c.executescript(
            "create table people(id integer primary key,name text);insert into people values(1,'one'),(2,'two');create view hidden as select * from people"
        )
        c.close()
        before = hashlib.sha256(self.path.read_bytes()).digest()
        self.assertEqual(
            src.sqlite_info(self.path, self.cfg)["tables"], [dict(schema="", table="people")]
        )
        self.cfg.table = "people"
        self.cfg.start = 2
        meta = src.sqlite_info(self.path, self.cfg, True)
        self.assertEqual(meta["rows"], [{"id": 2, "name": "two"}])
        self.assertEqual(meta["records"], 1)
        self.cfg.columns = ["missing"]
        with self.assertRaises(ValueError):
            src.sqlite_info(self.path, self.cfg)
        self.assertEqual(before, hashlib.sha256(self.path.read_bytes()).digest())

    def test_profile_and_query_restrictions(self):
        with self.assertRaises(ValueError):
            Profile(name="test", product="mysql", url="jdbc:mysql://user:pw@host/db?x=1")
        with self.assertRaises(ValueError):
            src.Config(table='a"; DROP TABLE b').validate_mapping("sqlite", False)
        with self.assertRaises(ValueError):
            src.Config(prefix="key:#{x}").validate_mapping("csv")
        self.assertIn("verify-full", src.jdbc_url(self.source))
        self.assertIn(
            "VERIFY_IDENTITY", src.jdbc_url({"product": "mysql", "url": "jdbc:mysql://db/sales"})
        )
        self.assertNotIn(
            "allowPublicKeyRetrieval", src.jdbc_url({"product": "mysql", "url": "jdbc:mysql://db/sales"})
        )

    def test_cli_credentials_are_separate(self):
        args, env = runner.native_args(
            {"kind": "db-import", "source_mode": "jdbc"},
            self.cfg,
            self.source,
            self.target,
            query="SELECT id,name FROM sales",
        )
        self.assertNotIn("private", " ".join(args))
        self.assertEqual(env["RIOT_JDBC_PASS"], "source-private")
        self.assertEqual(env["RIOT_REDIS_PASS"], "target-private")
        self.assertIn("record:#{id}", args)

    def test_stream_sets_independent_monotonic_ids(self):
        cfg = src.Config(stream_format="jsonl")
        a = {"stream": "orders", "id": "2-0", "fields": {"status": "ok"}}
        self.path.write_text(
            "\n".join(json.dumps(row) for row in (a, a | {"stream": "items"}, a | {"id": "10-0"}))
        )
        self.assertEqual(special.stream_data(self.path, cfg, True)["streams"], 2)
        self.path.write_text(json.dumps(a) + "\n" + json.dumps(a))
        with self.assertRaisesRegex(ValueError, "increase"):
            special.stream_data(self.path, cfg, True)

    def test_stream_xrange_repeated_field_order(self):
        cfg = src.Config(stream="audit", stream_format="xrange")
        fields = ["a", "1", "a", "2"]
        self.assertEqual(special.event(["12-0", fields], cfg), ("audit", "12-0", fields))
        cfg.preserve = False
        self.assertEqual(special.event(["12-0", fields], cfg)[1], "*")

    def test_unsafe_auto_replay_and_missing_profile_blocked(self):
        for mode, cfg in [
            ("rdb", src.Config(replace=True)),
            ("stream_file", src.Config(preserve=False)),
        ]:
            job = dict(file_id="f", kind=src.MODES[mode], source_mode=mode, watch_file=True)
            with self.assertRaisesRegex(ValueError, "manual"):
                runner.validate(job, cfg, self.target)
        with self.assertRaisesRegex(ValueError, "source"):
            runner.validate(dict(kind="db-import", source_mode="jdbc"), self.cfg, self.target)

    def test_stream_and_redis_separate_endpoints(self):
        srcp = {"product": "redis", "url": "redis://source:6401", "password": "src-only"}
        args, env = runner.native_args(
            {"source_mode": "redis", "kind": "redis-import"}, self.cfg, srcp, self.target
        )
        self.assertIn("--uri=redis://source:6401", args)
        self.assertIn("--target-uri=redis://target:12000", args)
        self.assertEqual(env["RIOT_TARGET_PASS"], "target-private")
        self.assertEqual(env["RIOT_REDIS_PASS"], "src-only")


class ProgressTests(unittest.IsolatedAsyncioTestCase):
    async def test_quick_job_with_unknown_total_retains_final_reading(self):
        import sys
        state={}
        await runner.native([sys.executable,"-c","print('Importing ] 0/?');print('Importing ] 17/?')"],{},state.update)
        self.assertEqual(state['processed'],17)
