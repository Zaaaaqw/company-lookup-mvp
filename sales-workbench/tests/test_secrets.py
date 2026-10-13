import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.secrets import delete_api_key, load_api_key, save_api_key


class SecretStoreTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    @patch("app.secrets._protect", return_value=b"encrypted")
    @patch("app.secrets._unprotect", return_value=b"sk-test")
    def test_api_key_round_trip(self, unprotect, protect):
        save_api_key(self.root, " sk-test ")

        self.assertEqual(load_api_key(self.root), "sk-test")
        self.assertEqual((self.root / "deepseek.key").read_bytes(), b"encrypted")
        self.assertNotIn(b"sk-test", (self.root / "deepseek.key").read_bytes())

    @patch("app.secrets._protect")
    def test_blank_api_key_is_rejected_without_writing(self, protect):
        with self.assertRaisesRegex(ValueError, "请输入 DeepSeek API Key"):
            save_api_key(self.root, "   ")

        self.assertFalse((self.root / "deepseek.key").exists())
        protect.assert_not_called()

    @patch("app.secrets._protect", side_effect=OSError("sk-test"))
    def test_encryption_failure_does_not_echo_key(self, protect):
        with self.assertRaises(RuntimeError) as raised:
            save_api_key(self.root, "sk-test")

        self.assertNotIn("sk-test", str(raised.exception))

    @patch("app.secrets._unprotect", return_value=b"\xffsk-test")
    def test_decryption_failure_does_not_echo_key(self, unprotect):
        (self.root / "deepseek.key").write_bytes(b"encrypted")

        with self.assertRaises(RuntimeError) as raised:
            load_api_key(self.root)

        self.assertNotIn("sk-test", str(raised.exception))

    def test_missing_api_key_loads_as_unconfigured(self):
        self.assertIsNone(load_api_key(self.root))

    def test_delete_removes_encrypted_file(self):
        path = self.root / "deepseek.key"
        path.write_bytes(b"encrypted")

        delete_api_key(self.root)

        self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
