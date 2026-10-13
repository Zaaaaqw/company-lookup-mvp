import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app, default_data_dir
from app.__main__ import HOST, PORT, build_app
from app.db import init_db


ROOT = Path(__file__).parents[1]


class RuntimeTest(unittest.TestCase):
    def test_frozen_app_uses_local_app_data(self):
        with tempfile.TemporaryDirectory() as local_app_data:
            with patch.dict(os.environ, {"LOCALAPPDATA": local_app_data}):
                with patch.object(sys, "frozen", True, create=True):
                    result = default_data_dir(Path("C:/installed/app"))

        self.assertEqual(result, Path(local_app_data) / "CompanyLookupMVP")

    def test_server_is_bound_to_localhost(self):
        self.assertEqual(HOST, "127.0.0.1")
        self.assertEqual(PORT, 5123)

    def test_build_app_initializes_testing_database(self):
        app = build_app({"TESTING": True, "DATABASE": ":memory:"})

        with app.app_context():
            init_db()
        self.assertTrue(any(rule.rule == "/" for rule in app.url_map.iter_rules()))

    def test_runtime_data_is_ignored(self):
        rules = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

        self.assertIn("data/", rules)
        self.assertIn("browser-profile/", rules)
        self.assertIn("diagnostics/", rules)
        self.assertIn(".venv/", rules)

    def test_tracked_source_contains_no_literal_credentials(self):
        suspicious_password = re.compile(
            r"(?i)(?:password|passwd)\s*[:=]\s*['\"][^'\"]+['\"]"
        )
        mainland_mobile = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
        checked = []
        for path in ROOT.rglob("*"):
            if not path.is_file() or any(
                part in {".venv", ".buildvenv", "data", "__pycache__"}
                for part in path.parts
            ):
                continue
            if path.suffix.lower() not in {".py", ".html", ".css", ".js", ".md", ".bat", ".txt"}:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertIsNone(suspicious_password.search(text), str(path))
            self.assertIsNone(mainland_mobile.search(text), str(path))
            checked.append(path)
        self.assertGreater(len(checked), 5)

    def test_windows_launcher_starts_app_module(self):
        launcher = (ROOT / "启动工作台.bat").read_text(encoding="utf-8")

        self.assertIn("-m app", launcher)
        self.assertIn("cd /d", launcher.lower())


if __name__ == "__main__":
    unittest.main()
