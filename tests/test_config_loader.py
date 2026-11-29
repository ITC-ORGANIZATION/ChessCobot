import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from config import loader as config_loader


class ConfigLoaderTests(unittest.TestCase):
    def test_defaults_present(self):
        cfg = config_loader.load_config()
        for key in ("models", "camera", "engine", "server", "recording", "middleware"):
            self.assertIn(key, cfg)
        self.assertEqual(cfg["server"]["port"], 8000)
        self.assertEqual(cfg["camera"]["native"]["width"], 1280)
        self.assertEqual(cfg["camera"]["ai"], {"width": 640, "height": 480})
        self.assertEqual(cfg["camera"]["fourcc"], "MJPG")

    def test_missing_file_uses_defaults(self):
        cfg = config_loader.load_config(Path(tempfile.gettempdir()) / "nope-does-not-exist.yaml")
        self.assertEqual(cfg["server"]["port"], 8000)
        self.assertTrue(cfg["_config_path"].endswith("nope-does-not-exist.yaml"))

    def test_yaml_overrides_merge_deeply(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(
                "server:\n  port: 9123\ncamera:\n  ai:\n    width: 320\n",
                encoding="utf-8",
            )
            cfg = config_loader.load_config(path)
        self.assertEqual(cfg["server"]["port"], 9123)
        self.assertEqual(cfg["server"]["host"], "0.0.0.0")
        self.assertEqual(cfg["camera"]["ai"]["width"], 320)
        # untouched sibling key survives the merge
        self.assertEqual(cfg["camera"]["ai"]["height"], 480)

    def test_deep_merge_does_not_mutate_defaults(self):
        before = copy.deepcopy(config_loader.DEFAULT_CONFIG)
        config_loader._deep_merge(config_loader.DEFAULT_CONFIG, {"server": {"port": 1}})
        self.assertEqual(config_loader.DEFAULT_CONFIG, before)

    def test_engine_path_per_platform(self):
        cfg = config_loader.load_config()
        with mock.patch.object(config_loader.sys, "platform", "win32"):
            self.assertTrue(config_loader.engine_path(cfg).endswith(".exe"))
        with mock.patch.object(config_loader.sys, "platform", "linux"):
            self.assertEqual(config_loader.engine_path(cfg), cfg["engine"]["path_linux"])

    def test_model_path_resolves_under_base_dir(self):
        cfg = config_loader.load_config()
        path = config_loader.model_path(cfg, "pieces")
        self.assertTrue(path.is_absolute())
        self.assertEqual(path.name, "pieces.pt")
        self.assertEqual(path.parent.name, "models")

    def test_resolve_path_accepts_absolute(self):
        absolute = Path(tempfile.gettempdir()) / "x.pt"
        self.assertEqual(config_loader.resolve_path(absolute), absolute)

    def test_persist_camera_index_keeps_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(
                "# ghi chú\ncamera:\n  index_windows: 1\n  index_linux: 0\n",
                encoding="utf-8",
            )
            cfg = {"_config_path": str(path), "camera": {}}
            with mock.patch.object(config_loader.sys, "platform", "win32"):
                self.assertTrue(config_loader.persist_camera_index(cfg, 2))
            text = path.read_text(encoding="utf-8")
        self.assertIn("index_windows: 2", text)
        self.assertIn("index_linux: 0", text)
        self.assertIn("# ghi chú", text)
        self.assertEqual(cfg["camera"]["index_windows"], 2)

    def test_persist_without_config_path_is_noop(self):
        self.assertFalse(config_loader.persist_camera_index({"camera": {}}, 3))


if __name__ == "__main__":
    unittest.main()
