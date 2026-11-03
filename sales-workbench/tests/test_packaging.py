import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PackagingTest(unittest.TestCase):
    def test_installer_version_is_050(self):
        iss = (ROOT / "packaging" / "CompanyLookupMVP.iss").read_text(encoding="utf-8")
        script = (ROOT / "packaging" / "build-installer.ps1").read_text(encoding="utf-8")
        self.assertIn('#define AppVersion "0.5.0"', iss)
        self.assertIn("OutputBaseFilename=企业客户查询工作台-Setup-0.5.0", iss)
        self.assertIn("Setup-0.5.0.exe", script)

    def test_packaged_entry_reuses_app_main(self):
        from app.__main__ import main
        from run_workbench import run

        self.assertIs(run, main)


if __name__ == "__main__":
    unittest.main()
