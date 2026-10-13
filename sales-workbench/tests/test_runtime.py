import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app import create_app, default_browser_profile_dir, default_data_dir
from app.__main__ import HOST, PORT, build_app
from app.db import init_db


ROOT = Path(__file__).parents[1]


class RuntimeTest(unittest.TestCase):
    @staticmethod
    def _create_database(path, *company_names):
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE companies (name TEXT NOT NULL)")
        connection.executemany(
            "INSERT INTO companies (name) VALUES (?)",
            [(name,) for name in company_names],
        )
        connection.commit()
        connection.close()

    @staticmethod
    def _company_names(path):
        connection = sqlite3.connect(path)
        try:
            return [row[0] for row in connection.execute("SELECT name FROM companies")]
        finally:
            connection.close()

    def test_frozen_app_uses_local_app_data(self):
        with tempfile.TemporaryDirectory() as local_app_data:
            with patch.dict(os.environ, {"LOCALAPPDATA": local_app_data}):
                with patch.object(sys, "frozen", True, create=True):
                    result = default_data_dir(Path("C:/installed/app"))

        self.assertEqual(result, Path(local_app_data) / "CompanyLookupMVP")

    def test_frozen_app_migrates_legacy_database_without_deleting_original(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            legacy = root_path / "installed" / "data"
            legacy.mkdir(parents=True)
            legacy_db = legacy / "workbench.db"
            self._create_database(legacy_db, "安装目录客户")
            with patch.dict(os.environ, {"LOCALAPPDATA": str(root_path / "localappdata")}):
                with patch.object(sys, "frozen", True, create=True):
                    result = default_data_dir(root_path / "installed" / "_internal" / "app")

            self.assertEqual(result, root_path / "localappdata" / "CompanyLookupMVP")
            self.assertEqual(self._company_names(result / "workbench.db"), ["安装目录客户"])
            self.assertEqual(self._company_names(legacy_db), ["安装目录客户"])

    def test_frozen_app_migrates_actual_internal_legacy_database(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            legacy_db = root_path / "installed" / "_internal" / "data" / "workbench.db"
            self._create_database(legacy_db, "真实旧包客户")

            with patch.dict(os.environ, {"LOCALAPPDATA": str(root_path / "localappdata")}):
                with patch.object(sys, "frozen", True, create=True):
                    result = default_data_dir(root_path / "installed" / "_internal" / "app")

            self.assertEqual(result, root_path / "localappdata" / "CompanyLookupMVP")
            self.assertEqual(self._company_names(result / "workbench.db"), ["真实旧包客户"])
            self.assertEqual(self._company_names(legacy_db), ["真实旧包客户"])

    def test_internal_legacy_database_wins_when_both_legacy_locations_exist(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            self._create_database(
                root_path / "installed" / "_internal" / "data" / "workbench.db",
                "内部目录客户",
            )
            self._create_database(
                root_path / "installed" / "data" / "workbench.db",
                "兼容目录客户",
            )

            with patch.dict(os.environ, {"LOCALAPPDATA": str(root_path / "localappdata")}):
                with patch.object(sys, "frozen", True, create=True):
                    result = default_data_dir(root_path / "installed" / "_internal" / "app")

            self.assertEqual(self._company_names(result / "workbench.db"), ["内部目录客户"])

    def test_frozen_app_keeps_existing_local_database(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            legacy = root_path / "installed" / "data"
            legacy.mkdir(parents=True)
            self._create_database(legacy / "workbench.db", "旧客户")
            target = root_path / "localappdata" / "CompanyLookupMVP"
            self._create_database(target / "workbench.db", "新客户")
            with patch.dict(os.environ, {"LOCALAPPDATA": str(root_path / "localappdata")}):
                with patch.object(sys, "frozen", True, create=True):
                    result = default_data_dir(root_path / "installed" / "_internal" / "app")

            self.assertEqual(result, target)
            self.assertEqual(self._company_names(target / "workbench.db"), ["新客户"])
            self.assertEqual(self._company_names(legacy / "workbench.db"), ["旧客户"])

    def test_failed_legacy_migration_falls_back_to_legacy_directory(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            legacy = root_path / "installed" / "data"
            legacy.mkdir(parents=True)
            legacy_db = legacy / "workbench.db"
            self._create_database(legacy_db, "旧客户")
            with patch.dict(os.environ, {"LOCALAPPDATA": str(root_path / "localappdata")}):
                with patch.object(sys, "frozen", True, create=True):
                    with patch("app._backup_database", side_effect=sqlite3.Error("backup failed")):
                        with self.assertWarnsRegex(UserWarning, "legacy data migration"):
                            result = default_data_dir(root_path / "installed" / "_internal" / "app")

            self.assertEqual(result, legacy)
            self.assertEqual(self._company_names(legacy_db), ["旧客户"])
            self.assertFalse(
                (root_path / "localappdata" / "CompanyLookupMVP" / "workbench.db").exists()
            )
            self.assertEqual(
                list((root_path / "localappdata" / "CompanyLookupMVP").glob("*.migration")),
                [],
            )

    def test_racing_new_database_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            legacy = root_path / "installed" / "data"
            legacy.mkdir(parents=True)
            self._create_database(legacy / "workbench.db", "旧客户")
            target = root_path / "localappdata" / "CompanyLookupMVP"

            def race_at_install(temp_path, target_path):
                self._create_database(target_path, "竞态新客户")
                raise FileExistsError(target_path)

            with patch.dict(os.environ, {"LOCALAPPDATA": str(root_path / "localappdata")}):
                with patch.object(sys, "frozen", True, create=True):
                    with patch("app.os.link", side_effect=race_at_install):
                        result = default_data_dir(
                            root_path / "installed" / "_internal" / "app"
                        )

            self.assertEqual(result, target)
            self.assertEqual(self._company_names(target / "workbench.db"), ["竞态新客户"])
            self.assertEqual(
                list(target.glob("*.migration")),
                [],
            )

    def test_cleanup_failure_after_install_keeps_new_database_selected(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            legacy = root_path / "installed" / "data"
            legacy_db = legacy / "workbench.db"
            self._create_database(legacy_db, "旧客户")
            target = root_path / "localappdata" / "CompanyLookupMVP"
            original_unlink = Path.unlink
            cleanup_attempts = 0

            def fail_first_temporary_cleanup(path, *args, **kwargs):
                nonlocal cleanup_attempts
                if path.suffix == ".migration":
                    cleanup_attempts += 1
                    if cleanup_attempts == 1:
                        raise PermissionError("temporary cleanup blocked")
                return original_unlink(path, *args, **kwargs)

            with patch.dict(os.environ, {"LOCALAPPDATA": str(root_path / "localappdata")}):
                with patch.object(sys, "frozen", True, create=True):
                    with patch(
                        "app.Path.unlink", autospec=True, side_effect=fail_first_temporary_cleanup
                    ):
                        result = default_data_dir(
                            root_path / "installed" / "_internal" / "app"
                        )

            self.assertEqual(result, target)
            self.assertEqual(cleanup_attempts, 2)
            self.assertEqual(self._company_names(target / "workbench.db"), ["旧客户"])
            self.assertEqual(list(target.glob("*.migration")), [])

    def test_persistent_cleanup_failure_after_install_keeps_new_database_selected(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            legacy = root_path / "installed" / "data"
            legacy_db = legacy / "workbench.db"
            self._create_database(legacy_db, "旧客户")
            target = root_path / "localappdata" / "CompanyLookupMVP"
            original_unlink = Path.unlink
            cleanup_attempts = 0

            def fail_temporary_cleanup(path, *args, **kwargs):
                nonlocal cleanup_attempts
                if path.suffix == ".migration":
                    cleanup_attempts += 1
                    raise PermissionError("temporary cleanup blocked")
                return original_unlink(path, *args, **kwargs)

            with patch.dict(os.environ, {"LOCALAPPDATA": str(root_path / "localappdata")}):
                with patch.object(sys, "frozen", True, create=True):
                    with patch(
                        "app.Path.unlink", autospec=True, side_effect=fail_temporary_cleanup
                    ):
                        with self.assertWarnsRegex(
                            UserWarning,
                            "installed database but temporary cleanup did not complete",
                        ):
                            result = default_data_dir(
                                root_path / "installed" / "_internal" / "app"
                            )

            self.assertEqual(result, target)
            self.assertEqual(cleanup_attempts, 2)
            self.assertEqual(self._company_names(target / "workbench.db"), ["旧客户"])
            self.assertEqual(len(list(target.glob("*.migration"))), 1)

    def test_migration_backup_captures_committed_wal_view_only(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            legacy_db = root_path / "installed" / "_internal" / "data" / "workbench.db"
            legacy_db.parent.mkdir(parents=True)
            writer = sqlite3.connect(legacy_db)
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("CREATE TABLE companies (name TEXT NOT NULL)")
            writer.execute("INSERT INTO companies VALUES ('已提交客户')")
            writer.commit()
            writer.execute("INSERT INTO companies VALUES ('未提交客户')")
            try:
                with patch.dict(os.environ, {"LOCALAPPDATA": str(root_path / "localappdata")}):
                    with patch.object(sys, "frozen", True, create=True):
                        result = default_data_dir(
                            root_path / "installed" / "_internal" / "app"
                        )
            finally:
                writer.rollback()
                writer.close()

            self.assertEqual(self._company_names(result / "workbench.db"), ["已提交客户"])

    def test_frozen_app_keeps_actual_legacy_profile_when_new_profile_is_absent(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            old_profile = root_path / "installed" / "_internal" / "data" / "browser-profile"
            old_profile.mkdir(parents=True)
            (old_profile / "Login Data").write_text("session", encoding="utf-8")
            new_data = root_path / "localappdata" / "CompanyLookupMVP"

            with patch.object(sys, "frozen", True, create=True):
                result = default_browser_profile_dir(
                    root_path / "installed" / "_internal" / "app", new_data
                )

            self.assertEqual(result, old_profile)

    def test_frozen_app_prefers_existing_new_profile_without_overwriting_it(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            old_profile = root_path / "installed" / "_internal" / "data" / "browser-profile"
            old_profile.mkdir(parents=True)
            new_profile = root_path / "localappdata" / "CompanyLookupMVP" / "browser-profile"
            new_profile.mkdir(parents=True)

            with patch.object(sys, "frozen", True, create=True):
                result = default_browser_profile_dir(
                    root_path / "installed" / "_internal" / "app", new_profile.parent
                )

            self.assertEqual(result, new_profile)

    def test_provider_receives_profile_path_independent_from_data_dir(self):
        root = Path(tempfile.gettempdir()) / "runtime-profile-selection"
        data_dir = root / "new-data"
        profile_dir = root / "legacy-profile"
        provider = Mock()
        service = Mock()
        with patch("app.default_data_dir", return_value=data_dir):
            with patch("app.default_browser_profile_dir", return_value=profile_dir):
                with patch("app.provider.EnterpriseProvider", return_value=provider) as provider_type:
                    with patch("app.query_service.QueryService", return_value=service):
                        create_app()

        provider_type.assert_called_once_with(profile_dir, data_dir / "diagnostics")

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

    def test_readme_distinguishes_source_and_installed_runtime_paths(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")

        self.assertIn("源码版运行目录", readme)
        self.assertIn("`data/workbench.db`", readme)
        self.assertIn("Windows 安装版", readme)
        self.assertIn("`%LOCALAPPDATA%\\CompanyLookupMVP\\workbench.db`", readme)
        self.assertIn("`%LOCALAPPDATA%\\CompanyLookupMVP\\browser-profile\\`", readme)
        self.assertIn("`%LOCALAPPDATA%\\CompanyLookupMVP\\diagnostics\\`", readme)
        self.assertIn("`<安装目录>\\_internal\\data\\browser-profile\\`", readme)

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
