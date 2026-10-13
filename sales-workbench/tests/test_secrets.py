import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.secrets import delete_api_key, has_api_key, load_api_key, save_api_key


class FailingWriteTemporaryFile:
    def __init__(self, handle):
        self.handle = handle
        self.name = handle.name

    def __enter__(self):
        self.handle.__enter__()
        return self

    def __exit__(self, *args):
        return self.handle.__exit__(*args)

    def write(self, data):
        raise OSError("disk full")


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

    @patch("app.secrets._protect", return_value=b"new-encrypted")
    @patch("app.secrets.os.replace", side_effect=OSError("replace failed"))
    def test_replace_failure_preserves_existing_key_and_cleans_temporary_file(
        self, replace, protect
    ):
        path = self.root / "deepseek.key"
        path.write_bytes(b"old-encrypted")

        with self.assertRaises(OSError):
            save_api_key(self.root, "sk-new")

        self.assertEqual(path.read_bytes(), b"old-encrypted")
        self.assertEqual(list(self.root.iterdir()), [path])

    @patch("app.secrets._protect", return_value=b"new-encrypted")
    def test_write_failure_preserves_existing_key_and_cleans_temporary_file(self, protect):
        path = self.root / "deepseek.key"
        path.write_bytes(b"old-encrypted")
        named_temporary_file = tempfile.NamedTemporaryFile

        def failing_write_file(*args, **kwargs):
            return FailingWriteTemporaryFile(named_temporary_file(*args, **kwargs))

        with patch("app.secrets.tempfile.NamedTemporaryFile", side_effect=failing_write_file):
            with self.assertRaises(OSError):
                save_api_key(self.root, "sk-new")

        self.assertEqual(path.read_bytes(), b"old-encrypted")
        self.assertEqual(list(self.root.iterdir()), [path])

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

    def test_api_key_presence_does_not_decrypt_file(self):
        self.assertFalse(has_api_key(self.root))
        (self.root / "deepseek.key").write_bytes(b"not-valid-dpapi")

        with patch("app.secrets._unprotect", side_effect=AssertionError("must not decrypt")):
            self.assertTrue(has_api_key(self.root))

    def test_delete_removes_encrypted_file(self):
        path = self.root / "deepseek.key"
        path.write_bytes(b"encrypted")

        delete_api_key(self.root)

        self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
