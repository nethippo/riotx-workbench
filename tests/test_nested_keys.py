import json
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from backend import import_runner, import_sources as src, json_import as ji, json_keys


class NestedKeyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.path = self.directory / "data.json"
        self.rows = [
            {
                "customer.id": f"code-{n}",
                "customer": {"region": "kr", "id": n, "info": {"n.m": "한글"}, "private": "other"},
                "tags": [{"lang": "ko"}, {"lang": "en"}],
                "name": f"name-{n}",
            }
            for n in range(25)
        ]
        self.path.write_text(json.dumps({"items": self.rows}))

    def config(self, **changes):
        options = dict(
            keys=[["customer", "region"], ["customer", "id"]],
            json_path=["items"],
            command="json.set",
            json_whole=True,
            allow_update=True,
        )
        cfg = src.Config(**(options | changes))
        cfg.validate_mapping("json")
        return src.Config.model_validate_json(cfg.model_dump_json())

    def staged(self, cfg, mode="json"):
        out = self.directory / "prepared"
        stats = {}
        count = ji.stage(self.path, mode, cfg, out, stats)
        records = [json.loads(line) for line in out.read_text().splitlines()]
        self.assertEqual(len(records), count)
        return records, stats

    async def test_nested_and_literal_dots_ordinals_and_indices_are_distinct(self):
        cfg = self.config(
            keys=[
                ["customer", "region"],
                "customer.id",
                ["customer", "id"],
                ["customer", "info", "n.m"],
                ["tags", 1, "lang"],
            ],
            row_in_key=True,
        )
        preview = await import_runner.preview("json", cfg, self.path, validate=True)
        self.assertEqual(preview["examples"][0], "record:kr:code-0:0:한글:en:1")
        tree = {tuple(x["path"]): x for x in preview["field_tree"]}
        self.assertEqual(tree["customer.id",]["example"], "code-0")
        self.assertEqual(tree["customer", "id"]["example"], "0")
        self.assertEqual(tree["tags", 1, "lang"]["example"], "en")
        check = json_keys.scan(self.path, "json", cfg)
        self.assertEqual(check["unique"], 25)
        self.assertEqual(
            [x["name"] for x in check["fields"]],
            [
                "$.customer.region",
                '$["customer.id"]',
                "$.customer.id",
                '$.customer.info["n.m"]',
                "$.tags[1].lang",
            ],
        )
        records, _ = self.staged(cfg)
        self.assertEqual(records[0][0], preview["examples"][0])
        self.assertEqual(json.loads(records[-1][1]), self.rows[-1])

    async def test_missing_after_preview_nested_fallback_and_field_statistics(self):
        self.rows[24]["customer"].pop("id")
        self.rows[24]["other"] = {"code": 456}
        self.path.write_text(json.dumps({"items": self.rows}))
        cfg = self.config()
        report = json_keys.scan(self.path, "json", cfg)
        self.assertEqual((report["missing"], report["blocked"]), (1, 1))
        self.assertEqual(report["fields"][1], dict(name="$.customer.id", missing=1, distinct=24))
        self.assertEqual(report["issues"][0]["field"], "$.customer.id")
        with self.assertRaisesRegex(ValueError, r"\$\.customer\.id.*#25"):
            await import_runner.preview("json", cfg, self.path, validate=True)
        cfg = self.config(json_missing="fallback", json_fallback=["other", "code"])
        self.assertTrue(json_keys.scan(self.path, "json", cfg)["valid"])
        records, stats = self.staged(cfg)
        self.assertEqual(records[-1][0], "record:kr:456")
        self.assertEqual(stats["substituted"], 1)

    def test_json_lines_projection_uses_literal_writer_and_preserves_selected_fields_only(self):
        self.path.write_text("\n".join(json.dumps(row) for row in self.rows))
        cfg = self.config(json_path=[], json_whole=False, columns=["name"])
        cfg.validate_mapping("jsonl")
        self.assertTrue(ji.literal_writer("jsonl", cfg))
        with self.assertRaisesRegex(ValueError, "literal data"):
            import_runner.native_args({"source_mode": "jsonl"}, cfg, {}, {})
        records, _ = self.staged(cfg, "jsonl")
        self.assertEqual(json.loads(records[0][1]), {"name": "name-0"})
        self.assertEqual(records[-1][0], "record:kr:24")
        self.assertEqual(json_keys.scan(self.path, "jsonl", cfg)["suggested_key"], ("customer", "id"))

    def test_nested_array_counts_and_duplicates(self):
        self.path.write_text(json.dumps([{"a": {"b": [1, 2]}}, {"a": {"b": [3, 4]}}]))
        cfg = self.config(json_path=[], keys=[["a", "b"]], json_duplicates="skip")
        report = json_keys.scan(self.path, "json", cfg)
        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(report["issues"][0]["field"], "$.a.b")
        records, stats = self.staged(cfg)
        self.assertEqual(records[0][0], "record:2")
        self.assertEqual(stats["skipped"], 1)

    def test_tree_bounds_and_types(self):
        items = [{"id": n} for n in range(5000)]
        tree, limited = ji.field_tree(
            [{"items": items, "nested": {"a": None}}, {"nested": {"a": 0, "b": True}}]
        )
        self.assertTrue(limited)
        fields = {tuple(n["path"]): n for n in tree}
        self.assertEqual(fields["nested", "a"]["types"], ["null", "integer"])
        self.assertNotIn("example", fields["nested", "a"])
        self.assertEqual(fields["items",]["example"], "5000")
        self.assertNotIn(("items", 3, "id"), fields)
        many, limited = ji.field_tree([{str(i): i for i in range(2000)}])
        self.assertTrue(limited)
        self.assertLessEqual(len(many), ji.TREE_LIMIT)

    def test_invalid_paths_and_non_json_inputs_are_rejected(self):
        for path in [
            [],
            ["one"],
            [0, "field"],
            ["a", -1],
            ["a", True],
            ["a", 0.5],
            ["a", None],
            ["a"] * 33,
        ]:
            with self.subTest(path=path), self.assertRaises((ValueError, ValidationError)):
                self.config(keys=[path])
        with self.assertRaisesRegex(ValueError, "Duplicate mapping"):
            self.config(keys=[["a", "b"], ["a", "b"]])
        with self.assertRaisesRegex(ValueError, "Select JSON"):
            src.Config(keys=[["a", "b"]]).validate_mapping("csv", False)
        self.assertIsNone(ji.lookup({"tags": {"0": "literal"}}, ("tags", 0)))
        self.assertIsNone(ji.lookup({"tags": ["x"]}, ("tags", "0")))
        self.assertIsNone(ji.lookup({"tags": []}, ("tags", 1)))
        self.assertIsNone(ji.lookup({"tags": None}, ("tags", 1)))
