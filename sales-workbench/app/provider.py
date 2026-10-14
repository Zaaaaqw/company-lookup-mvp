import re
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import quote, urljoin

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from .parser import parse_company_detail, parse_search_results


class ProviderNeedsLogin(RuntimeError):
    pass


class ProviderNoMatch(RuntimeError):
    pass


class ProviderTimeout(RuntimeError):
    pass


class EnterpriseProvider:
    HOME_URL = "https://www.qixin.com/"
    LOGIN_URL = "https://www.qixin.com/auth/login"

    def __init__(self, profile_dir: Path, diagnostics_dir: Path, headless: bool = False):
        self.profile_dir = Path(profile_dir)
        self.diagnostics_dir = Path(diagnostics_dir)
        self.headless = headless
        self._playwright = None
        self._context = None

    def _ensure_context(self, headless: Optional[bool] = None):
        requested_headless = self.headless if headless is None else headless
        if self._context is not None:
            return self._context
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self._playwright = sync_playwright().start()
        self._context = self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            channel="msedge",
            headless=requested_headless,
            viewport={"width": 1440, "height": 960},
        )
        return self._context

    def _new_page(self):
        context = self._ensure_context()
        return context.pages[0] if context.pages else context.new_page()

    def _check_auth(self, page) -> None:
        url = page.url.lower()
        if "/auth/login" in url or url.rstrip("/").endswith("/login"):
            raise ProviderNeedsLogin("需要重新登录")
        try:
            body_text = page.locator("body").inner_text(timeout=3000)
        except PlaywrightTimeoutError:
            return
        if any(marker in body_text for marker in ("请完成安全验证", "访问验证", "滑动验证")):
            raise ProviderNeedsLogin("需要完成页面验证")

    def _save_diagnostic(self, page, prefix: str) -> str:
        self.diagnostics_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        path = self.diagnostics_dir / f"{prefix}-{stamp}.png"
        page.screenshot(path=str(path), full_page=True)
        return str(path)

    def search(self, query: str) -> list:
        page = self._new_page()
        stage = "打开搜索结果"
        try:
            search_url = urljoin(self.HOME_URL, f"/search?key={quote(query, safe='')}")
            page.goto(search_url, wait_until="commit", timeout=30000)
            stage = "检查登录状态"
            self._check_auth(page)
            stage = "等待结果页"
            page.locator('a[href*="/company/"]:visible').first.wait_for(
                state="visible", timeout=30000
            )
            self._check_auth(page)
            candidates = parse_search_results(page.content())
            if not candidates:
                raise ProviderNoMatch("未找到匹配企业")
            return candidates
        except PlaywrightTimeoutError as error:
            try:
                self._save_diagnostic(page, "timeout")
            except Exception:
                pass
            raise ProviderTimeout(f"查询页面响应超时（{stage}）") from error
        except (ProviderNeedsLogin, ProviderNoMatch):
            raise
        except Exception:
            self._save_diagnostic(page, "search")
            raise

    def fetch_details(self, url: str) -> dict:
        page = self._new_page()
        source_url = urljoin(self.HOME_URL, url)
        try:
            page.goto(source_url, wait_until="commit", timeout=30000)
            self._check_auth(page)
            page.locator('tr:has-text("统一社会信用代码") td').nth(1).filter(
                has_text=re.compile(r"[0-9A-Z]{18}")
            ).wait_for(
                state="visible", timeout=30000
            )
            page.locator('tr:has-text("经营范围") td').nth(1).filter(
                has_text=re.compile(r"\S")
            ).wait_for(
                state="visible", timeout=30000
            )
            self._check_auth(page)
            return parse_company_detail(page.content(), page.url)
        except PlaywrightTimeoutError as error:
            self._check_auth(page)
            try:
                self._save_diagnostic(page, "detail-timeout")
            except Exception:
                pass
            raise ProviderTimeout("企业详情响应超时") from error
        except ProviderNeedsLogin:
            raise
        except Exception:
            self._check_auth(page)
            self._save_diagnostic(page, "detail")
            raise

    def open_login(self) -> None:
        self.close()
        context = self._ensure_context(headless=False)
        page = context.new_page()
        page.goto(self.LOGIN_URL, wait_until="domcontentloaded", timeout=30000)

    def close(self) -> None:
        if self._context is not None:
            self._context.close()
            self._context = None
        if self._playwright is not None:
            self._playwright.stop()
            self._playwright = None
