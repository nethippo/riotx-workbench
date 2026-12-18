import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from backend import import_sources as src, json_keys, json_import as ji, import_runner as runner


class JsonKeyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / "source.json"
        self.rows = [{"name": f"part-{i}", "version": "1", "bom-ref": str(i)} for i in range(25)]
        self.rows[22]["name"] = self.rows[1]["name"]
        self.rows[24].pop("version")
        self.save_rows()

    def save_rows(self):
        self.path.write_text(json.dumps({"parts": self.rows}))

    def cfg(self, keys=("name", "version"), **kw):
        return src.Config(
            json_path=["parts"],
            json_whole=True,
            command="json.set",
            keys=list(keys),
            allow_update=True,
            **kw,
        )

    def report(self, cfg, **kw):
        return json_keys.scan(self.path, "json", cfg, **kw)

    def staged(self, cfg):
        target = self.base / "staged"
        stats = {}
        count = ji.stage(self.path, "json", cfg, target, stats)
        lines = [json.loads(s) for s in target.read_text().splitlines()]
        self.assertEqual(len(lines), count)
        self.assertEqual(len(dict(lines)), count)
        return {key: json.loads(value) for key, value in lines}, stats

    async def test_full_validation_and_suggestion_beyond_twenty(self):
        cfg = self.cfg()
        check = self.report(cfg)
        self.assertEqual(check["suggested_key"], "bom-ref")
        self.assertFalse(check["valid"])
        self.assertEqual((check["records"], check["unique"], check["blocked"]), (25, 23, 2))
        self.assertEqual(
            check["fields"],
            [
                {"name": "name", "missing": 0, "distinct": 24},
                {"name": "version", "missing": 1, "distinct": 1},
            ],
        )
        self.assertEqual(
            [(x["row"], x["reason"], x["first"]) for x in check["issues"]],
            [(23, "duplicate", 2), (25, "missing", None)],
        )
        self.assertNotIn("record:part-", json.dumps(check))
        with self.assertRaisesRegex(ValueError, "Duplicate input key · 23"):
            await runner.preview("json", cfg, self.path, validate=True)
        with self.assertRaisesRegex(ValueError, 'version" · #25'):
            await runner.preview("json", self.cfg(keys=["version", "bom-ref"]), self.path, validate=True)
        good = self.cfg(keys=["bom-ref"])
        result = await runner.preview("json", good, self.path, validate=True)
        self.assertEqual((len(result["rows"]), result["records"]), (20, 25))
        self.assertTrue(self.report(good)["valid"])

    def test_skip_keeps_first_and_default_never_changes_values(self):
        cfg = self.cfg(json_missing="default", json_default="unknown", json_duplicates="skip")
        report = self.report(cfg)
        self.assertTrue(report["valid"])
        self.assertEqual(report["substituted"], 1)
        records, stats = self.staged(cfg)
        self.assertEqual(records["record:part-1:1"], self.rows[1])
        self.assertEqual(records["record:part-24:unknown"], self.rows[24])
        self.assertEqual(stats, {"input_records": 25, "skipped": 1, "substituted": 1})

    def test_overwrite_retains_last_and_fallback_uses_literal_name(self):
        cfg = self.cfg(json_missing="fallback", json_fallback="bom-ref", json_duplicates="overwrite")
        records, stats = self.staged(cfg)
        self.assertEqual(records["record:part-1:1"], self.rows[22])
        self.assertEqual(records["record:part-24:24"], self.rows[24])
        self.assertEqual(stats, {"input_records": 25, "overwritten": 1, "substituted": 1})
        self.assertEqual(self.report(cfg, masked=False)["issues"][0]["key"], "record:part-1:1")

    async def test_replacement_collisions_and_unresolved_fallback_block_all_writes(self):
        self.rows = [{"id": "x"}, {"id": None}]
        self.save_rows()
        with patch.object(ji, "client") as client:
            for cfg, reason in [
                (self.cfg(["id"], json_missing="default", json_default="x"), "Duplicate input key"),
                (self.cfg(["id"], json_missing="fallback", json_fallback="other"), "Missing or invalid"),
            ]:
                with self.subTest(reason=reason):
                    self.assertFalse(self.report(cfg)["valid"])
                    with (
                        tempfile.TemporaryDirectory() as tmp,
                        self.assertRaisesRegex(ValueError, reason),
                    ):
                        await ji.write(self.path, "json", cfg, {}, Path(tmp), MagicMock())
            client.assert_not_called()

    def test_full_csv_masking_and_formula_escaping(self):
        self.rows = [{"id": "=1+2"}] * 131
        self.save_rows()
        cfg = self.cfg(keys=["id"], prefix="")
        for masked in (True, False):
            data = io.BytesIO()
            check = self.report(cfg, masked=masked, export=data)
            self.assertEqual((check["issue_count"], len(check["issues"])), (130, 100))
            parsed = list(csv.reader(io.StringIO(data.read().decode("utf-8-sig"))))
            self.assertEqual(len(parsed), 131)
            self.assertEqual(parsed[-1][:4], ["131", "duplicate", "id", "1"])
            self.assertEqual(parsed[-1][-1], check["issues"][0]["key"] if masked else "'=1+2")

    def test_key_policies_require_json_and_valid_replacements(self):
        for cfg, mode in [
            (src.Config(json_duplicates="skip"), "csv"),
            (src.Config(json_missing="default", json_default="  "), "json"),
            (src.Config(json_missing="fallback"), "jsonl"),
        ]:
            with self.assertRaises(ValueError):
                cfg.validate_mapping(mode, False)

    def test_jsonl_projection_and_fixed_document(self):
        self.path.write_text('{"name":"one"}\n{"name":"two","id":0}\n')
        cfg = src.Config(
            keys=["id"],
            columns=["name"],
            command="json.set",
            json_missing="fallback",
            json_fallback="name",
        )
        self.assertTrue(ji.literal_writer("jsonl", cfg))
        check = json_keys.scan(self.path, "jsonl", cfg)
        self.assertTrue(check["valid"])
        target = self.base / "projection"
        ji.stage(self.path, "jsonl", cfg, target)
        key, value = json.loads(target.read_text().splitlines()[0])
        self.assertEqual((key, json.loads(value)), ("record:one", {"name": "one"}))
        self.path.write_text('[{"id":1},{"id":1}]')
        report = self.report(src.Config(json_document=True, prefix="fixed", command="set"))
        self.assertTrue(report["valid"])
        self.assertEqual((report["records"], report["unique"]), (1, 1))
