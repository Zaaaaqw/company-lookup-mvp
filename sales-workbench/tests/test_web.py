import tempfile
import unittest
from pathlib import Path

from app import create_app
from app.db import create_query, init_db, update_query, upsert_company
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


class WebTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.service = FakeQueryService()
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(Path(self.temp_dir.name) / "workbench.db"),
                "QUERY_SERVICE": self.service,
            }
        )
        self.context = self.app.app_context()
        self.context.push()
        init_db()
        self.client = self.app.test_client()

    def tearDown(self):
        self.context.pop()
        self.temp_dir.cleanup()

    def test_blueprint_is_registered(self):
        self.assertIn(bp.name, self.app.blueprints)

    def test_index_renders_recent_company(self):
        upsert_company({"name": "最近查询示例公司", "status": "存续"})

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("最近查询示例公司", response.get_data(as_text=True))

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


if __name__ == "__main__":
    unittest.main()
