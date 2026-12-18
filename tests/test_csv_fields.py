import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend import csv_fields, import_sources as src, import_runner, json_import, json_keys


class CsvFieldTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "input.csv"
        self.write(
            [
                ["ID", "Item label", "Enabled", "Qty", "Price", "Info"],
                ["001", "a", "true", "012", "2.5", '{"x":1}'],
                ["002", "b", "no", "0", "3.0", "[0,1]"],
            ]
        )

    def write(self, rows):
        with self.path.open("w", encoding="utf-8-sig", newline="") as file:
            csv.writer(file).writerows(rows)

    def config(self, **changes):
        cfg = src.Config(
            **(
                dict(
                    csv_indexed=True,
                    keys=["ID", "@2", "#2"],
                    columns=["#1", "#2", "@2", "#3", "#4", "#5", "#6"],
                    csv_types={"#3": "boolean", "#4": "integer", "#5": "number", "#6": "json"},
                    command="json.set",
                    allow_update=True,
                )
                | changes
            )
        )
        cfg.validate_mapping("csv")
        return src.Config.model_validate_json(cfg.model_dump_json())

    async def test_preview_scan_and_output_agree(self):
        cfg = self.config()
        before = self.path.read_bytes()
        pre = await import_runner.preview("csv", cfg, self.path, validate=True)
        self.assertEqual(pre["examples"], ["record:001:2:a", "record:002:2:b"])
        self.assertEqual(pre["columns"], [f"#{i}" for i in range(1, 7)])
        self.assertFalse(pre["csv_columns"][1]["by_name"])
        self.assertEqual(pre["csv_columns"][1]["field"], "Item label")
        self.assertEqual(
            [c["suggested_type"] for c in pre["csv_columns"]],
            ["string", "string", "boolean", "string", "number", "json"],
        )
        self.assertEqual(pre["csv_columns"][3]["examples"]["integer"], "12")
        self.assertEqual(pre["rows"][0]["#4"], "012")
        self.assertEqual(json_keys.scan(self.path, "csv", cfg)["unique"], 2)
        out = self.path.parent / "output"
        self.assertEqual(json_import.stage(self.path, "csv", cfg, out), 2)
        key, payload = json.loads(out.read_text().splitlines()[0])
        self.assertEqual(key, pre["examples"][0])
        self.assertEqual(
            json.loads(payload),
            {
                "ID": "001",
                "Item label": "a",
                "column_index_2": 2,
                "Enabled": True,
                "Qty": 12,
                "Price": 2.5,
                "Info": {"x": 1},
            },
        )
        self.assertEqual(self.path.read_bytes(), before)

    def test_hash_and_single_string_values(self):
        for command, single, with_row, expected in [
            ("hset", "", False, {"Qty": "12", "column_index_4": "4"}),
            ("set", "@4", False, "4"),
            ("set", "Qty", False, "12"),
            ("set", "Qty", True, '{"Qty":12,"row":1}'),
            ("set", "", False, '{"Qty":12,"column_index_4":4}'),
        ]:
            c = self.config(
                keys=["#4"],
                columns=["Qty", "@4"],
                csv_types={"Qty": "integer"},
                command=command,
                value=single,
                row_in_value=with_row,
            )
            row = next(src.rows(self.path, "csv", c))
            self.assertEqual(c.key(row, 1), "record:012")
            self.assertEqual(json_import.payload_for_row(c, row, 1), expected)
            self.assertTrue(json_import.literal_writer("csv", c))
            with self.assertRaisesRegex(ValueError, "Indexed CSV"):
                import_runner.native_args({"source_mode": "csv"}, c, {}, {})

    async def test_headerless_blank_duplicate_and_reserved_names(self):
        self.write(
            [
                ["a", "a", "", "column_1", "column_index_1", "@1", "#2", "9x", "other-name", "고객"],
                ["x", "y", "z", "t", "u", "v", "w", "0", "9", "고객1"],
            ]
        )
        cfg = self.config(
            keys=["#1", "@1", "#6", "#7", "고객"],
            columns=["#1", "#2", "@1", "#3", "#4", "#5"],
            csv_types={},
        )
        data = await import_runner.preview("csv", cfg, self.path)
        self.assertEqual(data["examples"], ["record:x:1:v:w:고객1"])
        self.assertEqual(
            [f["by_name"] for f in data["csv_columns"]],
            [False, False, False, True, True, False, False, False, False, True],
        )
        row = next(src.rows(self.path, "csv", cfg))
        payload = json.loads(json_import.payload_for_row(cfg, row, 1))
        self.assertEqual(
            payload,
            {
                "column_1_2": "x",
                "column_2": "y",
                "column_index_1_2": 1,
                "column_3": "z",
                "column_1": "t",
                "column_index_1": "u",
            },
        )
        cfg = self.config(header=False, skip=1, keys=["#3"], columns=["#1", "@3"], csv_types={})
        data = await import_runner.preview("csv", cfg, self.path)
        self.assertEqual(data["examples"], ["record:z"])
        self.assertEqual(data["records"], None)
        self.assertEqual(data["csv_columns"][0]["field"], "column_1")

    async def test_bad_cells_beyond_preview_block_before_redis(self):
        self.write([["ID", "Price USD"]] + [[i, "1.5"] for i in range(20)] + [[20, "bad-data"]])
        cfg = self.config(keys=["#1"], columns=["#2"], csv_types={"#2": "number"})
        r = json_keys.scan(self.path, "csv", cfg)
        self.assertFalse(r["valid"])
        self.assertEqual(r["issues"][0]["row"], 21)
        self.assertEqual(r["issues"][0]["reason"], "invalid_number")
        self.assertNotIn("bad-data", str(r))
        with (
            patch.object(json_import, "client") as client,
            self.assertRaisesRegex(ValueError, "Price USD.*#21"),
        ):
            await json_import.write(self.path, "csv", cfg, {}, self.path.parent, MagicMock())
        client.assert_not_called()

    def test_invalid_names_collisions_and_positions(self):
        for key in ["Item label", "#0", "#-1", "@0", "@1.5", "#01"]:
            with self.assertRaises(ValueError):
                self.config(keys=[key])
        for refs in [["#1", "ID"], ["#9"], ["@99"], ["unknown"]]:
            with self.assertRaises(ValueError):
                json_keys.scan(self.path, "csv", self.config(keys=refs))
        with self.assertRaises(ValueError):
            self.config(csv_types={"@2": "number"})
        for mode in ("json", "jsonl", "jdbc", "sqlite", "stream_file", "redis"):
            with self.assertRaisesRegex(ValueError, "indexed CSV"):
                src.Config(csv_indexed=True).validate_mapping(mode, False)
        r = json_keys.scan(self.path, "csv", self.config(row_in_value=True, row_field="column_index_2"))
        self.assertEqual(r["issues"][0]["reason"], "row_collision")
        r = json_keys.scan(self.path, "csv", self.config(keys=["@2"]))
        self.assertEqual(r["duplicates"], 1)

    def test_conversion_guards(self):
        for kind, raw in (
            ("number", "1e999"),
            ("integer", str(2**63)),
            ("integer", ""),
            ("boolean", "unknown"),
            ("json", '{"a":1,"a":2}'),
            ("json", "null"),
            ("json", "[NaN]"),
        ):
            with self.assertRaises(ValueError):
                csv_fields.convert(raw, kind)
        self.assertEqual(csv_fields.suggest(["0123", "4567"]), "string")
        self.assertEqual(csv_fields.suggest([str(2**63)]), "string")
        self.assertEqual(csv_fields.suggest(["", "10"]), "string")
        self.assertEqual(csv_fields.convert("  hello ", "string"), "  hello ")
