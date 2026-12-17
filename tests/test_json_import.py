import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, AsyncMock, patch

from backend import import_sources as src, json_import as ji, import_runner
from backend.localization import translate


class JsonImports(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.path = self.directory / "input.json"
        self.doc = {
            "$schema": "demo",
            "bomFormat": "CycloneDX",
            "serialNumber": "demo-id",
            "components": [
                {"bom-ref": "a", "extra data": {"nested.val": [1, None]}},
                {"bom-ref": "b", "other": True},
            ],
        }
        self.raw = b"\xef\xbb\xbf" + json.dumps(self.doc, indent=2).encode() + b"\n"
        self.path.write_bytes(self.raw)

    def config(self, **options):
        cfg = src.Config(allow_update=True, **options)
        cfg.validate_mapping("json")
        return cfg

    def test_preview_discovery_and_limited_sample(self):
        root = src.file_rows(self.path, src.Config(), "json")
        self.assertEqual(root["suggested_key"], "serialNumber")
        self.assertEqual(root["suggested_command"], "json.set")
        self.assertEqual(root["arrays"], [{"path": ["components"], "count": 2}])
        self.assertEqual(ji.compact_sample(root["rows"][0])["components"], "[2]")
        cfg = src.Config(json_path=["components"])
        preview = src.file_rows(self.path, cfg, "json")
        self.assertEqual(preview["suggested_key"], "bom-ref")
        self.assertIn("other", preview["columns"])
        self.assertEqual(preview["rows"], self.doc["components"])
        self.assertEqual(src.file_rows(self.path, cfg, "json", inspect=True)["records"], 2)

    async def test_array_key_uses_count_for_preview_validation_and_storage(self):
        self.doc["components"] = [{"id": i} for i in range(759)]
        self.path.write_text(json.dumps(self.doc))
        cfg = self.config(keys=["components"], prefix="sbom:", json_document=True, command="json.set")
        data = await import_runner.preview("json", cfg, self.path, validate=True)
        self.assertEqual(data["examples"], ["sbom:759"])
        self.assertEqual(data["array_lengths"]["components"], 759)
        self.assertEqual(ji.compact_sample(data["rows"][0])["components"], "[759]")
        with patch.object(ji, "client") as client:
            dest = client.return_value
            dest.aclose = AsyncMock()
            pipe = MagicMock()
            dest.pipeline.return_value.__aenter__.return_value = pipe
            pipe.execute = AsyncMock()
            await ji.write(self.path, "json", cfg, {}, self.directory, MagicMock())
            pipe.execute_command.assert_called_once_with("JSON.SET", "sbom:759", "$", self.path.read_bytes())
            pipe.execute.assert_awaited_once()

    async def test_projected_array_keys_use_counts_even_past_preview(self):
        rows = [{"id": str(i), "parts": i} for i in range(20)] + [{"id": "[42]", "parts": []}]
        self.path.write_text("\n".join(map(json.dumps, rows)))
        cfg = self.config(keys=["id", "parts"], columns=["id"], command="json.set")
        stats = await import_runner.preview("jsonl", cfg, self.path, inspect=True)
        self.assertTrue(ji.literal_writer("jsonl", cfg, stats))
        with self.assertRaisesRegex(ValueError, "literal"):
            import_runner.native_args({"source_mode": "jsonl", "file_source": stats}, cfg, None, None)
        staged = self.directory / "projected"
        self.assertEqual(ji.stage(self.path, "jsonl", cfg, staged), 21)
        key, payload = json.loads(staged.read_text().splitlines()[-1])
        self.assertEqual(key, "record:[42]:0")
        self.assertEqual(json.loads(payload), rows[-1])

    async def test_array_count_collisions_fail_before_writing(self):
        self.path.write_text('[{"parts":["a"]},{"parts":["b"]}]')
        cfg = self.config(keys=["parts"], json_whole=True, command="set")
        with patch.object(ji, "client") as client:
            with self.assertRaisesRegex(ValueError, "Duplicate input key · 2"):
                await ji.write(self.path, "json", cfg, {}, self.directory, MagicMock())
            client.assert_not_called()
        self.path.write_text('{"parts":{"id":1}}')
        with self.assertRaisesRegex(ValueError, "Missing or invalid key field"):
            await import_runner.preview("json", cfg, self.path, validate=True)

    def test_literal_fields_and_separate_sql_rules(self):
        cfg = self.config(keys=["bom-ref"], columns=["$schema", "a.b", "extra data", "--flag", "한글"])
        self.assertTrue(ji.literal_writer("json", cfg))
        self.assertTrue(ji.literal_writer("jsonl", cfg))
        with self.assertRaisesRegex(ValueError, "literal"):
            import_runner.native_args({"source_mode": "json"}, cfg, None, None)
        for mode in ("jdbc", "sqlite", "csv"):
            with self.assertRaisesRegex(ValueError, "bom-ref"):
                cfg.validate_mapping(mode, False)
        self.assertFalse(ji.literal_writer("json", src.Config(keys=["id"], columns=["name"])))

    def test_dotted_path_is_literal_and_preserves_heterogeneous_items(self):
        self.path.write_text(json.dumps({"a.b": self.doc["components"], "a": {"b": [{"id": 3}]}}))
        cfg = self.config(
            json_path=["a.b"], keys=["bom-ref"], prefix="item:", json_whole=True, command="json.set"
        )
        staged = self.directory / "stage"
        self.assertEqual(ji.stage(self.path, "json", cfg, staged), 2)
        records = [json.loads(s) for s in staged.read_text().splitlines()]
        self.assertEqual([key for key, _ in records], ["item:a", "item:b"])
        self.assertEqual([json.loads(payload) for _, payload in records], self.doc["components"])
        self.assertEqual(
            list(src.rows(self.path, "json", src.Config(json_path=["a", "b"]))), [{"id": 3}]
        )

    def test_duplicate_and_missing_fields(self):
        cfg = self.config(keys=["serialNumber"], columns=["$schema", "a.b"])
        with self.assertRaisesRegex(ValueError, r'Missing value field · "a\.b" · #1') as err:
            src.file_rows(self.path, cfg, "json", validate=True)
        self.assertEqual(translate(str(err.exception), "ko"), '값 필드가 누락되었습니다 · "a.b" · #1')
        self.assertNotIn("demo-id", str(err.exception))
        with self.assertRaisesRegex(ValueError, "Duplicate mapping field"):
            self.config(keys=["id"], columns=["x", "x"])
        for mode, cfg, raw in [
            ("json", src.Config(), '{"a":1,"a":2}'),
            ("json", src.Config(json_document=True), '{"a":1,"a":2}'),
            ("json", src.Config(json_path=["parts"]), '{"parts":[{"a":1,"a":2}]}'),
            ("jsonl", src.Config(), '{"a":1,"a":2}\n'),
        ]:
            self.path.write_text(raw)
            with self.assertRaisesRegex(ValueError, 'Duplicate JSON field · "a"'):
                list(src.rows(self.path, mode, cfg))

    def test_invalid_mapping_or_array(self):
        with self.assertRaisesRegex(ValueError, "Redis key"):
            self.config(prefix="", json_document=True, command="set")
        with self.assertRaisesRegex(ValueError, "document or an array"):
            self.config(json_document=True, json_path=["items"], command="json.set")
        with self.assertRaisesRegex(ValueError, "Nested values"):
            self.config(json_document=True)
        with self.assertRaisesRegex(ValueError, "JSON input"):
            src.Config(json_path=["items"]).validate_mapping("jsonl", False)
        with self.assertRaisesRegex(ValueError, "not found"):
            list(src.rows(self.path, "json", src.Config(json_path=["missing"])))
        with self.assertRaisesRegex(ValueError, "Expected an array"):
            list(src.rows(self.path, "json", src.Config(json_path=["serialNumber"])))
        self.path.write_text('{"items":[{},123]}')
        with self.assertRaisesRegex(ValueError, "entries must be objects"):
            list(src.rows(self.path, "json", src.Config(json_path=["items"])))

    async def test_duplicate_keys_after_preview_block_all_writes(self):
        rows = [{"id": i} for i in range(20)] + [{"id": 0}]
        self.path.write_text(json.dumps({"items": rows}))
        cfg = self.config(json_path=["items"], json_whole=True, command="set", keys=["id"])
        self.assertEqual(len(src.file_rows(self.path, cfg, "json")["rows"]), 20)
        with patch.object(ji, "client") as client:
            with self.assertRaisesRegex(ValueError, "Duplicate input key · 21"):
                await ji.write(self.path, "json", cfg, {}, self.directory, MagicMock())
            client.assert_not_called()

    async def test_set_fixed_key_preserves_all_bytes(self):
        self.path.write_bytes(b'\xef\xbb\xbf[{"id": 1}]\n')
        cfg = self.config(prefix="fixed", json_document=True, command="set")
        with patch.object(ji, "client") as client:
            dest = client.return_value
            dest.aclose = AsyncMock()
            pipe = MagicMock()
            pipe.execute = AsyncMock()
            dest.pipeline.return_value.__aenter__.return_value = pipe
            await ji.write(self.path, "json", cfg, {}, self.directory, MagicMock())
            pipe.set.assert_called_once_with("fixed", self.path.read_bytes())
            pipe.execute.assert_awaited_once()
            dest.aclose.assert_awaited_once()
