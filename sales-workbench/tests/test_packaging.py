import unittest


class PackagingTest(unittest.TestCase):
    def test_packaged_entry_reuses_app_main(self):
        from app.__main__ import main
        from run_workbench import run

        self.assertIs(run, main)


if __name__ == "__main__":
    unittest.main()
