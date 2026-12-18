import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from backend import import_runner, json_import, json_keys
from backend.import_sources import Config, file_rows


class RowNumberTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.source = self.folder / "input"

    def stage(self, mode, **kwargs):
        cfg = Config(allow_update=True, **kwargs)
        cfg.validate_mapping(mode)
        out = self.folder / f"out{len(list(self.folder.iterdir()))}"
        count = json_import.stage(self.source, mode, cfg, out)
        entries = [json.loads(line) for line in out.read_text().splitlines()]
        self.assertEqual(len(entries), count)
        return entries

    async def test_csv_preview_report_and_writer_agree_on_logical_rows(self):
        self.source.write_text('ignore\nid,name\nA,"multi\nline"\n\nA,둘\n')
        options = dict(skip=1, columns=["id", "name"], row_in_key=True, row_in_value=True)
        cfg = Config(**options)
        sample = await import_runner.preview("csv", cfg, self.source, validate=True)
        self.assertEqual(sample["examples"], ["record:1", "record:2"])
        report = json_keys.scan(self.source, "csv", cfg)
        self.assertTrue(report["valid"])
        self.assertEqual((report["records"], report["unique"]), (2, 2))
        self.assertEqual(
            self.stage("csv", **options),
            [
                ["record:1", {"id": "A", "name": "multi\nline", "row": "1"}],
                ["record:2", {"id": "A", "name": "둘", "row": "2"}],
            ],
        )
        options.update(keys=["id"], row_in_value=False)
        compound = self.stage("csv", **options)
        self.assertEqual([x[0] for x in compound], ["record:A:1", "record:A:2"])
        self.assertNotIn("row", compound[0][1])
        self.assertEqual(self.stage("csv", **options), compound)

    def test_headerless_csv_and_value_only_row(self):
        self.source.write_text("zero\none\n")
        entries = self.stage("csv", header=False, names=["id"], keys=["id"], row_in_value=True)
        self.assertEqual(entries, [["record:zero", {"row": "1"}], ["record:one", {"row": "2"}]])

    def test_json_array_items_keep_real_row_field(self):
        rows = [{"row": "a", "id": "x", "nested": [1]}, {"row": "b", "id": "x", "nested": []}]
        self.source.write_text(json.dumps({"items": rows}))
        options = dict(
            json_path=["items"],
            json_whole=True,
            keys=["row", "id"],
            row_in_key=True,
            command="json.set",
            row_in_value=True,
            row_field="순번",
        )
        keys = self.stage("json", **options)
        for n, (key, payload) in enumerate(keys, 1):
            original = rows[n - 1]
            self.assertEqual(key, f"record:{original['row']}:x:{n}")
            self.assertEqual(json.loads(payload), {**original, "순번": n})

    def test_json_lines_duplicate_policies_keep_original_positions(self):
        self.source.write_text('{"id":"a","n":23}\n\n{"id":"a","n":24}\n{"id":"b","n":25}\n')
        opts = dict(keys=["id"], columns=["n"], command="set", value="n", row_in_value=True)
        for policy, n in [("skip", 1), ("overwrite", 2)]:
            entries = self.stage("jsonl", json_duplicates=policy, **opts)
            self.assertEqual(
                [json.loads(v) for _, v in entries], [{"n": 22 + n, "row": n}, {"n": 25, "row": 3}]
            )
        opts.update(row_in_value=False, row_in_key=True)
        self.assertEqual(self.stage("jsonl", **opts)[2], ["record:b:3", "25"])

    def test_row_name_clash_past_the_sample_blocks_before_writes(self):
        self.source.write_text(json.dumps([{"id": i} for i in range(25)] + [{"id": 25, "row": 999}]))
        cfg = Config(row_in_key=True, row_in_value=True, columns=["id"])
        report = json_keys.scan(self.source, "json", cfg)
        self.assertFalse(report["valid"])
        self.assertEqual(report["issues"][0]["reason"], "row_collision")
        self.assertEqual(report["issues"][0]["row"], 26)
        with self.assertRaisesRegex(ValueError, "already exists.*#26"):
            file_rows(self.source, cfg, "json", validate=True)
        with self.assertRaisesRegex(ValueError, "already exists.*#26"):
            self.stage("json", row_in_key=True, row_in_value=True, columns=["id"])

    def test_whole_document(self):
        opts = dict(json_document=True, row_in_key=True, command="set")
        self.source.write_text('{"list":[1,2]}')
        self.assertEqual(
            json.loads(self.stage("json", row_in_value=True, **opts)[0][1]), {"list": [1, 2], "row": 1}
        )
        self.assertEqual(self.stage("json", **opts), [["record:1", None]])
        self.source.write_text('[{"id":"a"}]')
        self.assertEqual(self.stage("json", **opts), [["record:1", None]])
        with self.assertRaisesRegex(ValueError, "top-level records"):
            self.stage("json", row_in_value=True, **opts)

    def test_compatibility_and_validation(self):
        old = Config(keys=["id"], columns=["value"])
        self.assertEqual(old.key({"id": 1}, 7), "record:1")
        self.assertFalse(json_import.literal_writer("csv", old))
        self.assertFalse(json_import.literal_writer("json", old))
        for mode in ("csv", "json", "jsonl"):
            cfg = Config(row_in_key=True, columns=["name"], allow_update=True)
            cfg.validate_mapping(mode)
            with self.assertRaisesRegex(ValueError, "Missing input row"):
                cfg.key({})
            with self.assertRaisesRegex(ValueError, "Workbench file writer"):
                import_runner.native_args({"source_mode": mode}, cfg, {}, {})
            with self.assertRaisesRegex(ValueError, "valid row"):
                Config(row_in_value=True, row_field="1bad").validate_mapping(mode)
        for mode in ("jdbc", "redis", "rdb", "sqlite", "stream_file", "redis_stream"):
            with self.assertRaisesRegex(ValueError, "Row numbers require"):
                Config(row_in_key=True).validate_mapping(mode)
