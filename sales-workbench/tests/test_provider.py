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
            with self.assertRaisesRegex(ProviderTimeout, "打开首页"):
                self.provider.search("示例公司")

        page.screenshot.assert_called_once()
        page.close.assert_called_once()

    def test_search_uses_visible_company_input_and_waits_for_results(self):
        page = Mock(url="https://www.qixin.com/")
        body = Mock()
        body.inner_text.return_value = "企业信息调查专家"
        search = Mock()
        search_bar = Mock()
        button = Mock()
        old_button = Mock(first=Mock())
        result_link = Mock()
        search.locator.return_value = search_bar
        search_bar.locator.return_value = button

        def locator(selector):
            return {
                "body": body,
                'input[placeholder*="企业名称"]:visible': Mock(first=search),
                'a[href*="/company/"]:visible': Mock(first=result_link),
            }.get(selector, old_button)

        page.locator.side_effect = locator
        candidate = {"name": "示例公司", "url": "/company/1"}
        with patch.object(self.provider, "_new_page", return_value=page):
            with patch("app.provider.parse_search_results", return_value=[candidate]):
                result = self.provider.search("示例公司")

        self.assertEqual(result, [candidate])
        page.goto.assert_called_once_with(
            self.provider.HOME_URL, wait_until="commit", timeout=30000
        )
        search.wait_for.assert_called_once_with(state="visible", timeout=30000)
        search.fill.assert_called_once_with("示例公司")
        page.wait_for_timeout.assert_called_once_with(500)
        search.locator.assert_called_once_with("xpath=..")
        search_bar.locator.assert_called_once_with(".search-btn")
        button.click.assert_called_once()
        page.wait_for_url.assert_called_once_with(
            "**/search?**", wait_until="commit", timeout=30000
        )
        result_link.wait_for.assert_called_once_with(state="visible", timeout=30000)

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

    def test_fetch_details_waits_for_core_company_field(self):
        page = Mock(url="https://www.qixin.com/company/one")
        body = Mock()
        body.inner_text.return_value = "统一社会信用代码"
        core_field = Mock()
        page.locator.side_effect = lambda selector: (
            body if selector == "body" else Mock(first=core_field)
        )
        company = {"name": "示例公司", "credit_code": "TEST001"}

        with patch.object(self.provider, "_new_page", return_value=page):
            with patch("app.provider.parse_company_detail", return_value=company):
                result = self.provider.fetch_details("/company/one")

        self.assertEqual(result, company)
        page.goto.assert_called_once_with(
            "https://www.qixin.com/company/one", wait_until="commit", timeout=30000
        )
        page.locator.assert_any_call('text=/^[0-9A-Z]{18}$/')
        core_field.wait_for.assert_called_once_with(state="visible", timeout=30000)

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
