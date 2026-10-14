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

    def test_browser_context_uses_visible_edge(self):
        playwright = Mock()
        context = Mock()
        playwright.chromium.launch_persistent_context.return_value = context
        manager = Mock()
        manager.start.return_value = playwright

        with patch("app.provider.sync_playwright", return_value=manager):
            result = self.provider._ensure_context()

        self.assertIs(result, context)
        playwright.chromium.launch_persistent_context.assert_called_once_with(
            user_data_dir=str(self.provider.profile_dir),
            channel="msedge",
            headless=False,
            viewport={"width": 1440, "height": 960},
        )

    def test_new_page_reuses_the_visible_browser_tab(self):
        visible_page = Mock()
        context = Mock(pages=[visible_page])

        with patch.object(self.provider, "_ensure_context", return_value=context):
            result = self.provider._new_page()

        self.assertIs(result, visible_page)
        context.new_page.assert_not_called()

    def test_verification_page_requires_login(self):
        page = Mock(url="https://example.invalid/search")
        page.locator.return_value.inner_text.return_value = "请完成安全验证"

        with self.assertRaises(ProviderNeedsLogin):
            self.provider._check_auth(page)

    def test_search_converts_playwright_timeout(self):
        page = Mock()
        page.goto.side_effect = PlaywrightTimeoutError("timeout")

        with patch.object(self.provider, "_new_page", return_value=page):
            with self.assertRaisesRegex(ProviderTimeout, "打开搜索结果"):
                self.provider.search("示例公司")

        page.screenshot.assert_called_once()
        page.close.assert_not_called()

    def test_search_opens_encoded_results_url_and_waits_for_results(self):
        page = Mock(url="https://www.qixin.com/")
        body = Mock()
        body.inner_text.return_value = "企业信息调查专家"
        result_link = Mock()
        page.locator.side_effect = lambda selector: {
            "body": body,
            'a[href*="/company/"]:visible': Mock(first=result_link),
        }.get(selector, Mock(first=Mock()))
        candidate = {"name": "示例公司", "url": "/company/1"}
        with patch.object(self.provider, "_new_page", return_value=page):
            with patch("app.provider.parse_search_results", return_value=[candidate]):
                result = self.provider.search("示例公司")

        self.assertEqual(result, [candidate])
        page.goto.assert_called_once_with(
            "https://www.qixin.com/search?key=%E7%A4%BA%E4%BE%8B%E5%85%AC%E5%8F%B8",
            wait_until="commit",
            timeout=30000,
        )
        result_link.wait_for.assert_called_once_with(state="visible", timeout=30000)
        page.close.assert_not_called()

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

    def test_fetch_details_waits_for_complete_business_table(self):
        page = Mock(url="https://www.qixin.com/company/one")
        body = Mock()
        body.inner_text.return_value = "统一社会信用代码"
        credit_cells = Mock()
        credit_row = Mock()
        credit_cells.nth.return_value.filter.return_value = credit_row
        scope_cells = Mock()
        scope_row = Mock()
        scope_cells.nth.return_value.filter.return_value = scope_row
        page.locator.side_effect = lambda selector: {
            "body": body,
            'tr:has-text("统一社会信用代码") td': credit_cells,
            'tr:has-text("经营范围") td': scope_cells,
        }[selector]
        company = {"name": "示例公司", "credit_code": "TEST001"}

        with patch.object(self.provider, "_new_page", return_value=page):
            with patch("app.provider.parse_company_detail", return_value=company):
                result = self.provider.fetch_details("/company/one")

        self.assertEqual(result, company)
        page.goto.assert_called_once_with(
            "https://www.qixin.com/company/one", wait_until="commit", timeout=30000
        )
        credit_row.wait_for.assert_called_once_with(state="visible", timeout=30000)
        scope_row.wait_for.assert_called_once_with(state="visible", timeout=30000)
        page.close.assert_not_called()

    def test_fetch_details_checks_auth_before_waiting_for_company_field(self):
        page = Mock(url="https://www.qixin.com/auth/login")
        body = Mock()
        body.inner_text.return_value = "密码登录"
        core_field = Mock()
        cells = Mock()
        cells.nth.return_value.filter.return_value = core_field
        page.locator.side_effect = lambda selector: (
            body if selector == "body" else cells
        )

        with patch.object(self.provider, "_new_page", return_value=page):
            with self.assertRaises(ProviderNeedsLogin):
                self.provider.fetch_details("/company/one")

        core_field.wait_for.assert_not_called()

    def test_fetch_details_rechecks_delayed_auth_after_company_field_timeout(self):
        page = Mock(url="https://www.qixin.com/company/one")
        body = Mock()
        body.inner_text.side_effect = ["企业详情", "请完成安全验证"]
        core_field = Mock()
        core_field.wait_for.side_effect = PlaywrightTimeoutError("timeout")
        cells = Mock()
        cells.nth.return_value.filter.return_value = core_field
        page.locator.side_effect = lambda selector: (
            body if selector == "body" else cells
        )

        with patch.object(self.provider, "_new_page", return_value=page):
            with self.assertRaises(ProviderNeedsLogin):
                self.provider.fetch_details("/company/one")

        self.assertEqual(body.inner_text.call_count, 2)

    def test_fetch_details_keeps_non_auth_company_field_timeout(self):
        page = Mock(url="https://www.qixin.com/company/one")
        body = Mock()
        body.inner_text.return_value = "企业详情"
        core_field = Mock()
        core_field.wait_for.side_effect = PlaywrightTimeoutError("timeout")
        cells = Mock()
        cells.nth.return_value.filter.return_value = core_field
        page.locator.side_effect = lambda selector: (
            body if selector == "body" else cells
        )

        with patch.object(self.provider, "_new_page", return_value=page):
            with self.assertRaisesRegex(ProviderTimeout, "企业详情响应超时"):
                self.provider.fetch_details("/company/one")

        self.assertEqual(body.inner_text.call_count, 2)
        page.screenshot.assert_called_once()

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
