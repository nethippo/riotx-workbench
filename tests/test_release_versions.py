import json
from pathlib import Path
import runpy
import unittest


ROOT = Path(__file__).resolve().parents[1]
UPDATER = runpy.run_path(str(ROOT / "scripts/update-riotx.py"))


class ReleaseVersionTests(unittest.TestCase):
    def test_bundled_versions_and_deployment_defaults_agree(self):
        runtime = json.loads((ROOT / "runtime.json").read_text())
        workbench = runtime["workbench_version"]
        self.assertEqual(workbench.split(".")[0], runtime["version"].split(".")[0])
        self.assertIn("ARG RIOTX_VERSION=" + runtime["version"] + "\n", (ROOT / "Dockerfile").read_text())
        self.assertEqual(json.loads((ROOT / "ui/package.json").read_text())["version"], workbench)
        lock = json.loads((ROOT / "ui/package-lock.json").read_text())
        self.assertEqual(lock["version"], workbench)
        self.assertEqual(lock["packages"][""]["version"], workbench)
        for name in ("compose.yaml", "compose.load.yaml", "deploy/docker/compose.yaml", "deploy/docker/.env.example"):
            with self.subTest(name=name):
                self.assertIn(f"riotx-workbench:{workbench}", (ROOT / name).read_text())

    def test_runtime_update_preserves_workbench_minor_patch_and_dependencies(self):
        align = UPDATER["aligned_workbench_version"]
        self.assertEqual(align("2.7.4", "2.12.3"), "2.7.4")
        self.assertEqual(align("2.7.4", "3.0.0"), "3.7.4")
        old = json.loads((ROOT / "runtime.json").read_text())["workbench_version"]
        new = align(old, "99.0.0")
        changed = UPDATER["workbench_release_files"](ROOT, old, new)
        for path, content in changed.items():
            if path.suffix == ".json":
                obj = json.loads(content)
                self.assertEqual(obj["version"], new)
                if path.name == "package-lock.json":
                    packages = obj["packages"]
                    self.assertEqual(packages[""]["version"], new)
                    original = json.loads(path.read_text())["packages"]
                    self.assertEqual({k:v for k,v in packages.items() if k}, {k:v for k,v in original.items() if k})
            else:
                self.assertIn(f"riotx-workbench:{new}", content)
                self.assertNotIn(f"riotx-workbench:{old}", content)
