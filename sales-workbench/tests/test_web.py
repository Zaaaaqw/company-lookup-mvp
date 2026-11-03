import tempfile
import unittest
from datetime import date
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

from app import create_app
from app import sales
from app.ai_client import AIClientError
from app.db import (
    add_company_contact,
    add_purchase_item,
    create_ai_run,
    create_query,
    get_ai_run,
    get_company,
    init_db,
    list_company_contacts,
    list_purchase_items,
    save_ai_analysis,
    set_purchase_status,
    update_ai_run,
    update_query,
    upsert_company,
)
from app.web import bp


class FakeQueryService:
    def __init__(self):
        self.enqueue_calls = []
        self.choose_calls = []
        self.retry_calls = []
        self.login_calls = 0

    def enqueue(self, query, force_refresh=False):
        self.enqueue_calls.append((query, force_refresh))
        return 77

    def choose(self, query_id, candidate_index):
        self.choose_calls.append((query_id, candidate_index))
        if candidate_index > 1:
            raise ValueError("候选序号超出范围")

    def retry(self, query_id):
        self.retry_calls.append(query_id)

    def open_login(self):
        self.login_calls += 1


class FakeAIAnalysisService:
    def __init__(self):
        self.enqueue_calls = []

    def enqueue(self, company_id):
        self.enqueue_calls.append(company_id)
        return 88


class WebTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.service = FakeQueryService()
        self.ai_service = FakeAIAnalysisService()
        self.csrf_token = "test-process-csrf-token"
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(Path(self.temp_dir.name) / "workbench.db"),
                "DATA_DIR": self.temp_dir.name,
                "QUERY_SERVICE": self.service,
                "AI_ANALYSIS_SERVICE": self.ai_service,
                "CSRF_TOKEN": self.csrf_token,
            }
        )
        self.context = self.app.app_context()
        self.context.push()
        init_db()
        self.client = self.app.test_client()
        self.client.environ_base["HTTP_X_CSRF_TOKEN"] = self.csrf_token

    def tearDown(self):
        self.context.pop()
        self.temp_dir.cleanup()

    def test_blueprint_is_registered(self):
        self.assertIn(bp.name, self.app.blueprints)

    def test_rejects_non_loopback_host_even_when_origin_matches(self):
        response = self.client.post(
            "/api/queries",
            json={"query": "恶意主机请求"},
            headers={"Host": "attacker.invalid", "Origin": "http://attacker.invalid"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.service.enqueue_calls, [])

    def test_state_changing_posts_require_correct_csrf_token(self):
        untrusted_client = self.app.test_client()

        missing = untrusted_client.post("/api/queries", json={"query": "缺少令牌"})
        incorrect = untrusted_client.post(
            "/api/queries",
            json={"query": "错误令牌"},
            headers={"X-CSRF-Token": "wrong-token"},
        )

        self.assertEqual(missing.status_code, 403)
        self.assertEqual(incorrect.status_code, 403)
        self.assertEqual(self.service.enqueue_calls, [])

    def test_form_post_accepts_hidden_csrf_token(self):
        company_id = upsert_company({"name": "表单令牌公司", "status": "存续"})
        browser_client = self.app.test_client()

        response = browser_client.post(
            f"/companies/{company_id}/purchase-status",
            data={"purchase_status": "已采购", "_csrf_token": self.csrf_token},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(get_company(company_id)["purchase_status"], "已采购")

    def test_index_renders_recent_company(self):
        upsert_company({"name": "最近查询示例公司", "status": "存续"})

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("最近查询示例公司", response.get_data(as_text=True))
        self.assertIn("未采购", response.get_data(as_text=True))

    def test_index_links_to_ai_settings(self):
        response = self.client.get("/")

        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('href="/settings"', html)
        self.assertIn("AI 设置", html)

    def test_index_links_to_company_list(self):
        response = self.client.get("/")

        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('href="/companies"', html)
        self.assertIn("客户列表", html)

    def test_company_list_renders_all_companies_with_detail_links_and_statuses(self):
        ids = []
        for index in range(11):
            ids.append(
                upsert_company(
                    {
                        "name": f"列表企业{index}",
                        "industry": "制造业",
                        "queried_at": f"2026-10-{index + 1:02d}T10:00:00",
                    }
                )
            )
        set_purchase_status(ids[0], "已采购")

        response = self.client.get("/companies")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("11 家企业", html)
        self.assertIn("列表企业0", html)
        self.assertIn("列表企业10", html)
        self.assertIn(f'href="/companies/{ids[0]}"', html)
        self.assertIn("制造业", html)
        self.assertIn("已采购", html)
        self.assertIn("未采购", html)
        self.assertIn("待生成 AI 推荐", html)

    def test_company_list_renders_latest_ai_recommendation_details(self):
        company_id = upsert_company({"name": "推荐列表企业"})
        save_ai_analysis(
            company_id,
            "deepseek-chat",
            {
                "recommendations": [
                    {
                        "name": "AcrelEMS 企业微电网能效管理平台",
                        "category": "能源管理",
                        "reason": "适合统一监测厂区能源使用情况。",
                    }
                ]
            },
        )

        response = self.client.get("/companies")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("AcrelEMS 企业微电网能效管理平台", html)
        self.assertIn("能源管理", html)
        self.assertIn("适合统一监测厂区能源使用情况。", html)

    def test_company_list_searches_by_trimmed_company_name(self):
        upsert_company({"name": "上海安科瑞示例公司"})
        upsert_company({"name": "上海能源示例公司"})
        upsert_company({"name": "北京自动化示例公司"})

        response = self.client.get("/companies?q=%20上海%20")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('value="上海"', html)
        self.assertIn("2 家企业", html)
        self.assertIn("上海安科瑞示例公司", html)
        self.assertIn("上海能源示例公司", html)
        self.assertNotIn("北京自动化示例公司", html)

    def test_company_list_treats_search_wildcards_as_company_name_text(self):
        upsert_company({"name": "百分比%示例公司"})
        upsert_company({"name": "普通示例公司"})

        response = self.client.get("/companies?q=%25")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("1 家企业", html)
        self.assertIn("百分比%示例公司", html)
        self.assertNotIn("普通示例公司", html)

    def test_company_list_paginates_twenty_companies_and_keeps_search(self):
        for index in range(21):
            upsert_company(
                {
                    "name": f"上海分页企业{index:02d}",
                    "queried_at": f"2026-10-{index + 1:02d}T10:00:00",
                }
            )
        upsert_company({"name": "北京分页企业"})

        first_response = self.client.get("/companies?q=上海")
        first_html = first_response.get_data(as_text=True)
        second_response = self.client.get("/companies?q=上海&page=2")
        second_html = second_response.get_data(as_text=True)

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(first_html.count('class="customer-directory-row"'), 20)
        self.assertIn("21 家企业", first_html)
        self.assertIn("第 1 / 2 页", first_html)
        self.assertIn("q=%E4%B8%8A%E6%B5%B7&amp;page=2", first_html)
        self.assertEqual(second_response.status_code, 200)
        self.assertEqual(second_html.count('class="customer-directory-row"'), 1)
        self.assertIn("第 2 / 2 页", second_html)
        self.assertIn("上海分页企业00", second_html)
        self.assertNotIn("北京分页企业", second_html)

    def test_company_list_clamps_page_to_available_range(self):
        for index in range(21):
            upsert_company({"name": f"边界分页企业{index:02d}"})

        response = self.client.get("/companies?page=999")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("第 2 / 2 页", html)
        self.assertEqual(html.count('class="customer-directory-row"'), 1)

    def test_company_list_renders_clickable_page_numbers(self):
        for index in range(41):
            upsert_company({"name": f"页码企业{index:02d}"})

        response = self.client.get("/companies?page=2")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('class="pagination-page current"', html)
        self.assertIn('aria-current="page">2</a>', html)
        self.assertIn('href="/companies?page=1"', html)
        self.assertIn('href="/companies?page=3"', html)

    def test_company_list_uses_first_page_for_invalid_page_value(self):
        upsert_company({"name": "无效页码示例企业"})

        response = self.client.get("/companies?page=not-a-number")

        self.assertEqual(response.status_code, 200)
        self.assertIn("无效页码示例企业", response.get_data(as_text=True))

    def test_index_exposes_csrf_token_to_javascript_fetches(self):
        response = self.client.get("/")

        html = response.get_data(as_text=True)
        javascript = (Path(self.app.root_path) / "static" / "app.js").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            f'<meta name="csrf-token" content="{self.csrf_token}">', html
        )
        self.assertIn('"X-CSRF-Token"', javascript)

    @patch("app.secrets._unprotect", return_value=b"sk-private-value")
    def test_settings_only_displays_configured_status(self, unprotect):
        (Path(self.temp_dir.name) / "deepseek.key").write_bytes(b"encrypted")

        response = self.client.get("/settings")

        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("已配置", html)
        self.assertNotIn("sk-private-value", html)

    def test_settings_displays_unconfigured_status(self):
        response = self.client.get("/settings")

        self.assertEqual(response.status_code, 200)
        self.assertIn("未配置", response.get_data(as_text=True))

    def test_settings_can_display_and_delete_damaged_encrypted_key(self):
        path = Path(self.temp_dir.name) / "deepseek.key"
        path.write_bytes(b"not-valid-dpapi")

        with patch("app.secrets._unprotect", side_effect=AssertionError("must not decrypt")):
            configured = self.client.get("/settings")
            deleted = self.client.post(
                "/settings/api-key/delete",
                follow_redirects=True,
            )

        self.assertEqual(configured.status_code, 200)
        self.assertIn("已配置", configured.get_data(as_text=True))
        self.assertEqual(deleted.status_code, 200)
        self.assertIn("未配置", deleted.get_data(as_text=True))
        self.assertFalse(path.exists())

    @patch("app.secrets._protect", return_value=b"encrypted")
    def test_settings_saves_trimmed_key_without_echoing_it(self, protect):
        secret = "sk-private-value"

        response = self.client.post(
            "/settings/api-key",
            data={"api_key": f"  {secret}  "},
            follow_redirects=False,
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual((Path(self.temp_dir.name) / "deepseek.key").read_bytes(), b"encrypted")
        self.assertNotIn(secret, response.get_data(as_text=True))

    @patch("app.secrets._protect")
    def test_settings_rejects_blank_key_without_writing(self, protect):
        path = Path(self.temp_dir.name) / "deepseek.key"
        path.write_bytes(b"existing-encrypted")

        with patch("app.secrets._unprotect", side_effect=AssertionError("must not decrypt")):
            response = self.client.post("/settings/api-key", data={"api_key": "   "})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(path.read_bytes(), b"existing-encrypted")
        self.assertIn("已配置", response.get_data(as_text=True))

    def test_settings_deletes_encrypted_key(self):
        path = Path(self.temp_dir.name) / "deepseek.key"
        path.write_bytes(b"encrypted")

        response = self.client.post("/settings/api-key/delete", follow_redirects=False)

        self.assertEqual(response.status_code, 302)
        self.assertFalse(path.exists())

    def test_settings_connection_test_requires_saved_key(self):
        calls = []
        self.app.config["AI_CONNECTION_CHECKER"] = calls.append

        response = self.client.post("/settings/api-key/test")

        self.assertEqual(response.status_code, 400)
        self.assertIn("请先保存 DeepSeek API Key", response.get_data(as_text=True))
        self.assertEqual(calls, [])

    @patch("app.web.load_api_key", return_value="sk-private")
    def test_settings_connection_test_uses_saved_key_and_redirects(self, load_api_key):
        calls = []
        self.app.config["AI_CONNECTION_CHECKER"] = calls.append

        response = self.client.post("/settings/api-key/test", follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls, ["sk-private"])
        self.assertIn("连接测试成功", response.get_data(as_text=True))
        load_api_key.assert_called_once_with(Path(self.temp_dir.name))

    @patch("app.web.load_api_key", return_value="sk-private")
    def test_settings_connection_test_returns_sanitized_client_error(self, load_api_key):
        def reject(_api_key):
            raise AIClientError("DeepSeek API Key 无效")

        self.app.config["AI_CONNECTION_CHECKER"] = reject

        response = self.client.post("/settings/api-key/test")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_data(as_text=True), "DeepSeek API Key 无效")
        self.assertNotIn("sk-private", response.get_data(as_text=True))

    @patch("app.web.load_api_key", return_value="sk-private")
    def test_settings_connection_test_sanitizes_unknown_client_error(self, load_api_key):
        def reject(_api_key):
            raise AIClientError("sk-private upstream response body")

        self.app.config["AI_CONNECTION_CHECKER"] = reject

        response = self.client.post("/settings/api-key/test")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_data(as_text=True), "AI 分析失败，请稍后重试")

    @patch("app.web.load_api_key", side_effect=RuntimeError("DPAPI leaked detail"))
    def test_settings_connection_test_handles_damaged_saved_key(self, load_api_key):
        response = self.client.post("/settings/api-key/test")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_data(as_text=True),
            "DeepSeek API Key 读取失败，请删除后重新保存",
        )
        self.assertNotIn("DPAPI leaked detail", response.get_data(as_text=True))

    def test_server_rendered_post_forms_include_hidden_csrf_token(self):
        (Path(self.temp_dir.name) / "deepseek.key").write_bytes(b"encrypted")
        company_id = upsert_company({"name": "表单防护公司", "status": "存续"})
        add_purchase_item(company_id, {"item_name": "电表"})
        add_company_contact(company_id, {"name": "王工"})

        for path in ("/settings", f"/companies/{company_id}"):
            with self.subTest(path=path):
                html = self.client.get(path).get_data(as_text=True)
                self.assertEqual(
                    html.lower().count('method="post"'),
                    html.count('name="_csrf_token"'),
                )
                self.assertIn(f'value="{self.csrf_token}"', html)

    def test_valid_query_is_trimmed_and_created(self):
        response = self.client.post(
            "/api/queries", json={"query": "  示例公司  ", "force_refresh": True}
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.get_json(), {"id": 77, "status": "queued"})
        self.assertEqual(self.service.enqueue_calls, [("示例公司", True)])

    def test_empty_query_is_rejected_without_job(self):
        response = self.client.post("/api/queries", json={"query": "   "})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["field"], "query")
        self.assertEqual(self.service.enqueue_calls, [])

    def test_query_status_returns_only_public_fields(self):
        query_id = create_query("示例公司")
        update_query(
            query_id,
            status="awaiting_choice",
            candidates=[{"name": "示例公司", "url": "/company/1"}],
            diagnostic_path="C:/private/diagnostic.png",
        )

        response = self.client.get(f"/api/queries/{query_id}")
        data = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["status"], "awaiting_choice")
        self.assertNotIn("diagnostic_path", data)
        self.assertEqual(
            set(data),
            {"id", "status", "candidates", "company_id", "error_code", "error_message"},
        )

    def test_missing_query_returns_404(self):
        response = self.client.get("/api/queries/999")

        self.assertEqual(response.status_code, 404)

    def test_candidate_selection_validates_bounds(self):
        response = self.client.post("/api/queries/1/select", json={"candidate_index": 9})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["field"], "candidate_index")

    def test_retry_delegates_to_service(self):
        response = self.client.post("/api/queries/12/retry")

        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.service.retry_calls, [12])

    def test_login_action_delegates_to_service(self):
        response = self.client.post("/api/login")

        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.service.login_calls, 1)

    def test_ai_analysis_post_enqueues_existing_company(self):
        company_id = upsert_company({"name": "AI 路由示例公司"})

        response = self.client.post(f"/api/companies/{company_id}/ai-analysis")

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.get_json(), {"id": 88, "status": "queued"})
        self.assertEqual(self.ai_service.enqueue_calls, [company_id])

    def test_ai_analysis_post_returns_404_for_missing_company(self):
        response = self.client.post("/api/companies/999/ai-analysis")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.ai_service.enqueue_calls, [])

    def test_ai_analysis_run_returns_only_public_fields(self):
        company_id = upsert_company({"name": "AI 状态示例公司"})
        run_id = create_ai_run(company_id)
        update_ai_run(run_id, status="failed", error_message="分析失败，请稍后重试")

        response = self.client.get(f"/api/ai-analysis-runs/{run_id}")
        data = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(data), {"id", "company_id", "status", "error_message"}
        )
        self.assertEqual(data["status"], "failed")
        self.assertNotIn("created_at", data)
        self.assertNotIn("updated_at", data)

    def test_ai_analysis_run_api_returns_persisted_public_error_messages(self):
        company_id = upsert_company({"name": "AI 公开错误示例公司"})
        for message in (
            "请先在 AI 设置中保存 DeepSeek API Key",
            "DeepSeek API Key 无效",
            "DeepSeek 请求过于频繁，请稍后重试",
            "AI 分析失败，请稍后重试",
        ):
            with self.subTest(message=message):
                run_id = create_ai_run(company_id)
                update_ai_run(run_id, status="failed", error_message=message)

                response = self.client.get(f"/api/ai-analysis-runs/{run_id}")

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json()["error_message"], message)

    def test_missing_ai_analysis_run_returns_404(self):
        response = self.client.get("/api/ai-analysis-runs/999")

        self.assertEqual(response.status_code, 404)

    def test_cross_site_header_rejects_every_state_changing_post_without_mutation(self):
        company_id = upsert_company({"name": "跨站防护公司", "status": "存续"})
        item_id = add_purchase_item(company_id, {"item_name": "保留电表"})
        contact_id = add_company_contact(company_id, {"name": "保留联系人"})
        secret_path = Path(self.temp_dir.name) / "deepseek.key"
        secret_path.write_bytes(b"keep-encrypted")
        cross_site = {"Sec-Fetch-Site": "cross-site"}
        requests = [
            ("/api/queries", {"json": {"query": "不得创建"}}),
            ("/api/queries/1/select", {"json": {"candidate_index": 0}}),
            ("/api/queries/1/retry", {}),
            ("/api/login", {}),
            (f"/api/companies/{company_id}/ai-analysis", {}),
            ("/settings/api-key", {"data": {"api_key": "不得保存"}}),
            ("/settings/api-key/delete", {}),
            ("/settings/api-key/test", {}),
            (
                f"/companies/{company_id}/purchase-status",
                {"data": {"purchase_status": "已采购"}},
            ),
            (
                f"/companies/{company_id}/purchase-items",
                {"data": {"item_name": "不得新增"}},
            ),
            (f"/companies/{company_id}/purchase-items/{item_id}/delete", {}),
            (
                f"/companies/{company_id}/contacts",
                {"data": {"name": "不得新增"}},
            ),
            (f"/companies/{company_id}/contacts/{contact_id}/delete", {}),
        ]

        for path, kwargs in requests:
            with self.subTest(path=path):
                response = self.client.post(path, headers=cross_site, **kwargs)
                self.assertEqual(response.status_code, 403)

        self.assertEqual(self.service.enqueue_calls, [])
        self.assertEqual(self.service.choose_calls, [])
        self.assertEqual(self.service.retry_calls, [])
        self.assertEqual(self.service.login_calls, 0)
        self.assertEqual(self.ai_service.enqueue_calls, [])
        self.assertEqual(secret_path.read_bytes(), b"keep-encrypted")
        self.assertEqual(get_company(company_id)["purchase_status"], "未采购")
        self.assertEqual([item["id"] for item in list_purchase_items(company_id)], [item_id])
        self.assertEqual(
            [contact["id"] for contact in list_company_contacts(company_id)], [contact_id]
        )

    def test_mismatched_origin_is_rejected_and_same_origin_is_accepted(self):
        rejected = self.client.post(
            "/api/queries",
            json={"query": "跨来源请求"},
            headers={"Origin": "https://attacker.invalid"},
        )
        accepted = self.client.post(
            "/api/queries",
            json={"query": "同来源请求"},
            headers={"Origin": "http://localhost"},
        )

        self.assertEqual(rejected.status_code, 403)
        self.assertEqual(accepted.status_code, 202)
        self.assertEqual(self.service.enqueue_calls, [("同来源请求", False)])

    def test_company_detail_renders_groups(self):
        company_id = upsert_company(
            {
                "name": "详情示例公司",
                "status": "存续",
                "credit_code": "TEST009",
                "risk_summary": {"经营风险": 2},
            }
        )

        response = self.client.get(f"/companies/{company_id}")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("详情示例公司", html)
        self.assertIn("企业概览", html)
        self.assertIn("工商信息", html)
        self.assertIn("联系方式", html)
        self.assertIn("风险摘要", html)
        self.assertIn("采购状态", html)
        self.assertIn("采购明细", html)
        self.assertIn("对接联系人", html)
        self.assertIn('name="item_name"', html)
        self.assertIn('name="contact"', html)

    def test_company_detail_renders_ai_empty_state_and_generation_control(self):
        company_id = upsert_company({"name": "待分析示例公司", "status": "存续"})

        response = self.client.get(f"/companies/{company_id}")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("AI 企业理解与产品推荐", html)
        self.assertIn("生成 AI 分析", html)
        self.assertIn("潜在需求", html)
        self.assertIn("销售建议问题", html)
        self.assertIn("尚未生成 AI 分析", html)
        self.assertIn('id="generate-ai-analysis"', html)
        self.assertIn('id="ai-analysis-status"', html)
        self.assertIn('src="/static/company.js"', html)
        self.assertIn('href="/settings"', html)
        self.assertIn("AI 设置", html)

    def test_company_detail_renders_latest_saved_ai_analysis_and_five_recommendations(self):
        company_id = upsert_company({"name": "已分析示例公司", "status": "存续"})
        recommendations = [
            {
                "name": f"官方产品{i}",
                "category": f"产品类别{i}",
                "reason": f"推荐理由{i}",
                "scenario": f"适用场景{i}",
                "source_url": f"https://official.example/products/{i}",
            }
            for i in range(1, 7)
        ]
        save_ai_analysis(
            company_id,
            "deepseek-chat",
            {
                "business_summary": "企业业务摘要",
                "potential_needs": ["配电监控", "能耗治理"],
                "recommendations": recommendations,
                "sales_questions": ["目前如何统计能耗？", "是否计划改造配电系统？"],
                "disclaimer": "AI 结果仅供销售准备参考。",
            },
        )

        response = self.client.get(f"/companies/{company_id}")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("企业业务摘要", html)
        self.assertIn("配电监控", html)
        self.assertIn("官方产品1", html)
        self.assertIn("产品类别1", html)
        self.assertIn("推荐理由1", html)
        self.assertIn("适用场景1", html)
        self.assertIn("目前如何统计能耗？", html)
        self.assertIn("AI 结果仅供销售准备参考。", html)
        self.assertIn(
            'href="https://official.example/products/1" target="_blank" rel="noreferrer"',
            html,
        )
        self.assertIn("官方产品5", html)
        self.assertNotIn("官方产品6", html)

    def test_company_detail_escapes_ai_generated_text(self):
        company_id = upsert_company({"name": "转义示例公司", "status": "存续"})
        hostile_text = '<img src=x onerror="alert(1)">'
        save_ai_analysis(
            company_id,
            "deepseek-chat",
            {
                "business_summary": hostile_text,
                "potential_needs": [hostile_text],
                "recommendations": [
                    {
                        "name": hostile_text,
                        "category": hostile_text,
                        "reason": hostile_text,
                        "scenario": hostile_text,
                        "source_url": "https://official.example/products/1",
                    }
                ],
                "sales_questions": [hostile_text],
                "disclaimer": hostile_text,
            },
        )

        html = self.client.get(f"/companies/{company_id}").get_data(as_text=True)

        self.assertNotIn(hostile_text, html)
        self.assertIn("&lt;img src=x onerror=&#34;alert(1)&#34;&gt;", html)

    def test_failed_ai_run_does_not_hide_previous_successful_analysis(self):
        company_id = upsert_company({"name": "保留分析示例公司", "status": "存续"})
        save_ai_analysis(
            company_id,
            "deepseek-chat",
            {
                "business_summary": "上一版成功摘要",
                "potential_needs": [],
                "recommendations": [],
                "sales_questions": [],
                "disclaimer": "仅供参考",
            },
        )
        run_id = create_ai_run(company_id)
        update_ai_run(run_id, status="failed", error_message="本次生成失败，请稍后重试")

        html = self.client.get(f"/companies/{company_id}").get_data(as_text=True)

        self.assertIn("上一版成功摘要", html)

    def test_company_detail_passes_latest_ai_analysis_to_template(self):
        company_id = upsert_company({"name": "分析上下文公司", "status": "存续"})
        save_ai_analysis(company_id, "deepseek-chat", {"business_summary": "上下文摘要"})

        with patch("app.web.render_template", return_value="detail") as render_template:
            response = self.client.get(f"/companies/{company_id}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            render_template.call_args.kwargs["analysis"]["result"]["business_summary"],
            "上下文摘要",
        )

    def test_company_javascript_uses_csrf_bounded_polling_and_text_only_errors(self):
        javascript = (Path(self.app.root_path) / "static" / "company.js").read_text(
            encoding="utf-8"
        )

        self.assertIn('meta[name="csrf-token"]', javascript)
        self.assertIn('"X-CSRF-Token"', javascript)
        self.assertIn("/api/companies/", javascript)
        self.assertIn("/api/ai-analysis-runs/", javascript)
        self.assertIn("response.ok", javascript)
        self.assertIn("setTimeout", javascript)
        self.assertIn("1000", javascript)
        self.assertIn("AbortController", javascript)
        self.assertIn("pagehide", javascript)
        self.assertIn("error instanceof TypeError", javascript)
        self.assertIn("textContent", javascript)
        self.assertNotIn("innerHTML", javascript)

    def test_company_detail_receives_purchase_and_contact_context(self):
        company_id = upsert_company({"name": "上下文示例公司", "status": "存续"})
        add_purchase_item(company_id, {"item_name": "电能表", "model": "ADL400"})
        phone = "1380013" + "8000"
        add_company_contact(company_id, {"name": "王工", "contact": phone})

        with patch("app.web.render_template", return_value="detail") as render_template:
            response = self.client.get(f"/companies/{company_id}")

        self.assertEqual(response.status_code, 200)
        context = render_template.call_args.kwargs
        self.assertEqual(context["purchase_items"][0]["model"], "ADL400")
        self.assertEqual(context["contacts"][0]["name"], "王工")

    def test_purchase_status_form_updates_company_with_prg(self):
        company_id = upsert_company({"name": "状态示例公司", "status": "存续"})

        response = self.client.post(
            f"/companies/{company_id}/purchase-status",
            data={"purchase_status": "  已采购  "},
            follow_redirects=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(get_company(company_id)["purchase_status"], "已采购")

    def test_purchase_item_form_creates_trimmed_item_with_prg(self):
        company_id = upsert_company({"name": "采购示例公司", "status": "存续"})

        response = self.client.post(
            f"/companies/{company_id}/purchase-items",
            data={
                "item_name": "  导轨式电能表  ",
                "model": "  ADL400  ",
                "quantity": "  3  ",
                "amount": "  2500  ",
                "purchased_at": "  2026-10-13  ",
            },
            follow_redirects=True,
        )

        self.assertEqual(response.status_code, 200)
        item = list_purchase_items(company_id)[0]
        self.assertEqual(item["item_name"], "导轨式电能表")
        self.assertEqual(item["model"], "ADL400")
        self.assertEqual(item["quantity"], "3")
        self.assertEqual(item["amount"], "2500")
        self.assertEqual(item["purchased_at"], "2026-10-13")

    def test_contact_form_creates_trimmed_contact_with_prg(self):
        company_id = upsert_company({"name": "联系人示例公司", "status": "存续"})

        response = self.client.post(
            f"/companies/{company_id}/contacts",
            data={"name": "  王工  ", "contact": "  1380013" + "8000  ", "needs": "  电表  "},
            follow_redirects=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list_company_contacts(company_id)[0]["name"], "王工")
        self.assertEqual(list_company_contacts(company_id)[0]["contact"], "1380013" + "8000")
        self.assertEqual(list_company_contacts(company_id)[0]["needs"], "电表")

    def test_sales_profile_and_contact_position_forms(self):
        company_id = upsert_company({"name": "导出信息公司", "status": "存续"})

        profile_response = self.client.post(
            f"/companies/{company_id}/sales-profile",
            data={"project_name": "  数据中心项目  ", "customer_nature": "  总包  "},
        )
        contact_response = self.client.post(
            f"/companies/{company_id}/contacts",
            data={"name": "  李经理  ", "position": "  项目负责人  ", "contact": "  ", "needs": ""},
        )

        self.assertEqual(profile_response.status_code, 302)
        self.assertEqual(contact_response.status_code, 302)
        self.assertEqual(get_company(company_id)["project_name"], "数据中心项目")
        self.assertEqual(get_company(company_id)["customer_nature"], "总包")
        contact = list_company_contacts(company_id)[0]
        self.assertEqual(contact["position"], "项目负责人")
        self.assertEqual(contact["contact"], "")

        html = self.client.get(f"/companies/{company_id}").get_data(as_text=True)
        self.assertIn("项目名称", html)
        self.assertIn("性质（甲方/总包）", html)
        self.assertIn("职位", html)
        self.assertIn("电话（选填）", html)

    def test_sales_profile_rejects_invalid_nature_without_mutation(self):
        company_id = upsert_company({"name": "性质校验公司", "status": "存续"})

        response = self.client.post(
            f"/companies/{company_id}/sales-profile",
            data={"project_name": "不应保存", "customer_nature": "经销商"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(get_company(company_id).get("project_name", ""), "")

    def test_blank_required_follow_up_fields_are_rejected(self):
        company_id = upsert_company({"name": "校验示例公司", "status": "存续"})

        item_response = self.client.post(
            f"/companies/{company_id}/purchase-items", data={"item_name": "   "}
        )
        contact_response = self.client.post(
            f"/companies/{company_id}/contacts", data={"name": "   "}
        )

        self.assertEqual(item_response.status_code, 400)
        self.assertEqual(contact_response.status_code, 400)

    def test_invalid_purchase_status_is_rejected_without_changing_company(self):
        company_id = upsert_company({"name": "状态校验示例公司", "status": "存续"})
        initial_status = get_company(company_id)["purchase_status"]

        response = self.client.post(
            f"/companies/{company_id}/purchase-status",
            data={"purchase_status": "  未知状态  "},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(get_company(company_id)["purchase_status"], initial_status)

    def test_follow_up_routes_return_404_for_missing_company(self):
        missing_company_id = 999

        write_response = self.client.post(
            f"/companies/{missing_company_id}/purchase-items",
            data={"item_name": "电表"},
        )
        delete_response = self.client.post(
            f"/companies/{missing_company_id}/contacts/1/delete"
        )

        self.assertEqual(write_response.status_code, 404)
        self.assertEqual(delete_response.status_code, 404)

    def test_follow_up_deletes_require_matching_company_and_record_ids(self):
        company_id = upsert_company({"name": "删除示例公司", "status": "存续"})
        other_company_id = upsert_company({"name": "其他示例公司", "status": "存续"})
        item_id = add_purchase_item(company_id, {"item_name": "电表"})
        contact_id = add_company_contact(company_id, {"name": "王工"})

        wrong_item_response = self.client.post(
            f"/companies/{other_company_id}/purchase-items/{item_id}/delete"
        )
        wrong_contact_response = self.client.post(
            f"/companies/{other_company_id}/contacts/{contact_id}/delete"
        )
        item_response = self.client.post(
            f"/companies/{company_id}/purchase-items/{item_id}/delete",
            follow_redirects=True,
        )
        contact_response = self.client.post(
            f"/companies/{company_id}/contacts/{contact_id}/delete",
            follow_redirects=True,
        )

        self.assertEqual(wrong_item_response.status_code, 404)
        self.assertEqual(wrong_contact_response.status_code, 404)
        self.assertEqual(item_response.status_code, 200)
        self.assertEqual(contact_response.status_code, 200)
        self.assertEqual(list_purchase_items(company_id), [])
        self.assertEqual(list_company_contacts(company_id), [])

    def test_export_latest_customer_status_xlsx(self):
        company_id = upsert_company(
            {"name": "导出目标公司", "queried_at": "2026-11-03T02:50:57+00:00"}
        )
        from app import db as db_module

        db_module.update_company_sales_profile(company_id, "储能项目", "甲方")
        set_purchase_status(company_id, "已采购")
        contact_id = add_company_contact(
            company_id,
            {"name": "赵经理", "position": "采购经理", "contact": "00123"},
        )
        db_module.get_db().execute(
            "UPDATE companies SET sales_stage='已报价' WHERE id=?", (company_id,)
        )
        sales.insert_communication(
            company_id,
            (contact_id, "赵经理", "2026-11-02T16:20", "电话", "确认报价范围", ""),
        )
        other_id = upsert_company({"name": "其他公司"})
        db_module.get_db().execute(
            "UPDATE companies SET sales_stage='待联系' WHERE id=?", (other_id,)
        )
        db_module.get_db().commit()

        with patch("app.web.sales.beijing_now") as now:
            now.return_value.date.return_value = date(2026, 11, 4)
            response = self.client.get("/companies/export.xlsx?q=导出&stage=已报价")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.mimetype,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertTrue(response.data.startswith(b"PK"))
        self.assertIn("filename*=UTF-8''", response.headers["Content-Disposition"])
        self.assertIn("2026-11-04", response.headers["Content-Disposition"])
        workbook = load_workbook(BytesIO(response.data))
        sheet = workbook["客户最新状态"]
        self.assertEqual(sheet.max_row, 2)
        self.assertEqual(
            [cell.value for cell in sheet[2]],
            ["导出目标公司", "储能项目", "甲方", "采购", "确认报价范围", "采购经理", "00123", "2026-11-02"],
        )

        self.assertEqual(self.client.get("/companies/export.xlsx?stage=bad").status_code, 400)
        self.assertEqual(
            self.client.get(
                "/companies/export.xlsx", headers={"Host": "attacker.invalid"}
            ).status_code,
            403,
        )

    def test_query_timestamps_render_as_dates_while_sales_times_keep_minutes(self):
        company_id = upsert_company(
            {"name": "日期显示公司", "queried_at": "2026-11-03T18:50:57+00:00"}
        )
        from app import db as db_module

        sales.insert_communication(
            company_id,
            (None, "", "2026-11-02T10:30", "电话", "保留具体沟通时间", ""),
        )
        sales.insert_task(company_id, None, "", "2026-11-04T09:45", "保留回访时间")
        db_module.get_db().commit()

        pages = [
            self.client.get("/").get_data(as_text=True),
            self.client.get("/companies").get_data(as_text=True),
            self.client.get(f"/companies/{company_id}").get_data(as_text=True),
        ]

        for html in pages:
            self.assertIn("2026-11-04", html)
            self.assertNotIn("2026-11-03T18:50:57+00:00", html)
        detail = pages[2]
        self.assertIn("2026-11-02 10:30", detail)
        self.assertIn("2026-11-04 09:45", detail)


if __name__ == "__main__":
    unittest.main()
