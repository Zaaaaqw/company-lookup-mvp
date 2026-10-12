import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from app.provider import EnterpriseProvider, ProviderNeedsLogin, ProviderTimeout


class ProviderTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.provider = EnterpriseProvider(root / "profile", root / "diagnostics")

    def tearDown(self):
        self.provider.close()
        self.temp_dir.cleanup()

    def test_login_url_requires_login(self):
        page = Mock(url="https://example.invalid/auth/login")
        page.locator.return_value.inner_text.return_value = "密码登录"

        with self.assertRaises(ProviderNeedsLogin):
            self.provider._check_auth(page)

    def test_verification_page_requires_login(self):
        page = Mock(url="https://example.invalid/search")
        page.locator.return_value.inner_text.return_value = "请完成安全验证"

        with self.assertRaises(ProviderNeedsLogin):
            self.provider._check_auth(page)

    def test_search_converts_playwright_timeout(self):
        page = Mock()
        page.goto.side_effect = PlaywrightTimeoutError("timeout")

        with patch.object(self.provider, "_new_page", return_value=page):
            with self.assertRaises(ProviderTimeout):
                self.provider.search("示例公司")

        page.close.assert_called_once()

    def test_unexpected_failure_saves_diagnostic_screenshot(self):
        page = Mock(url="https://example.invalid/search")
        page.goto.side_effect = RuntimeError("changed")

        with patch.object(self.provider, "_new_page", return_value=page):
            with self.assertRaises(RuntimeError):
                self.provider.search("示例公司")

        page.screenshot.assert_called_once()
        screenshot_path = Path(page.screenshot.call_args.kwargs["path"])
        self.assertEqual(screenshot_path.parent.name, "diagnostics")
        self.assertTrue(screenshot_path.parent.exists())

    def test_close_releases_context_and_playwright(self):
        context = Mock()
        playwright = Mock()
        self.provider._context = context
        self.provider._playwright = playwright

        self.provider.close()

        context.close.assert_called_once()
        playwright.stop.assert_called_once()
        self.assertIsNone(self.provider._context)
        self.assertIsNone(self.provider._playwright)


if __name__ == "__main__":
    unittest.main()
