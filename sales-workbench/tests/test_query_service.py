import tempfile
import threading
import time
import unittest
from pathlib import Path

from app import create_app
from app.db import find_company_by_name, get_company, get_query, init_db, upsert_company
from app.parser import PageChangedError
from app.provider import ProviderNeedsLogin
from app.query_service import QueryService


class FakeProvider:
    def __init__(self):
        self.search_results = [
            {
                "name": "示例公司",
                "status": "存续",
                "legal_representative": "张三",
                "region": "上海市",
                "credit_code": "TEST001",
                "url": "https://example.invalid/company/1",
            }
        ]
        self.company = {
            "name": "示例公司",
            "credit_code": "TEST001",
            "business_scope": "软件开发",
            "status": "在营",
            "former_names": [],
            "risk_summary": {},
            "extra_data": {},
        }
        self.search_error = None
        self.detail_error = None
        self.search_calls = []
        self.detail_calls = []
        self.login_calls = 0
        self.search_thread = None
        self.login_thread = None
        self.close_thread = None

    def search(self, query):
        self.search_thread = threading.get_ident()
        self.search_calls.append(query)
        if self.search_error:
            raise self.search_error
        return self.search_results

    def fetch_details(self, url):
        self.detail_calls.append(url)
        if self.detail_error:
            raise self.detail_error
        return self.company

    def open_login(self):
        self.login_thread = threading.get_ident()
        self.login_calls += 1

    def close(self):
        self.close_thread = threading.get_ident()


class QueryServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(Path(self.temp_dir.name) / "workbench.db"),
            }
        )
        self.context = self.app.app_context()
        self.context.push()
        init_db()
        self.provider = FakeProvider()
        self.service = QueryService(self.app, self.provider)

    def tearDown(self):
        self.service.shutdown()
        self.context.pop()
        self.temp_dir.cleanup()

    def wait_for_status(self, query_id, *statuses):
        deadline = time.time() + 2
        while time.time() < deadline:
            job = get_query(query_id)
            if job["status"] in statuses:
                return job
            time.sleep(0.01)
        self.fail("Query did not reach status: " + ", ".join(statuses))

    def add_second_candidate(self):
        self.provider.search_results.append(
            {
                "name": "示例公司二",
                "status": "存续",
                "legal_representative": "李四",
                "region": "江苏省",
                "credit_code": "TEST002",
                "url": "https://example.invalid/company/2",
            }
        )

    def test_cache_hit_succeeds_without_provider_call(self):
        company_id = upsert_company(
            {"name": "示例公司", "credit_code": "TEST001", "business_scope": "软件开发"}
        )

        query_id = self.service.enqueue("示例公司")
        job = self.wait_for_status(query_id, "succeeded")

        self.assertEqual(job["company_id"], company_id)
        self.assertEqual(self.provider.search_calls, [])

    def test_incomplete_cache_is_refreshed_from_provider(self):
        incomplete_id = upsert_company({"name": "示例公司", "credit_code": "OLD001"})

        query_id = self.service.enqueue("示例公司")
        job = self.wait_for_status(query_id, "succeeded")

        self.assertEqual(self.provider.search_calls, ["示例公司"])
        self.assertEqual(job["company_id"], incomplete_id)
        self.assertEqual(get_company(job["company_id"])["credit_code"], "TEST001")

    def test_single_candidate_fetches_and_saves_company(self):
        query_id = self.service.enqueue("示例公司", force_refresh=True)

        job = self.wait_for_status(query_id, "succeeded")

        self.assertEqual(get_company(job["company_id"])["status"], "在营")
        self.assertEqual(self.provider.detail_calls, ["https://example.invalid/company/1"])

    def test_incomplete_detail_is_rejected_without_saving_company(self):
        self.provider.company = {"name": "示例公司", "credit_code": "TEST001"}

        query_id = self.service.enqueue("示例公司", force_refresh=True)
        job = self.wait_for_status(query_id, "failed")

        self.assertEqual(job["error_code"], "page_changed")
        self.assertIsNone(find_company_by_name("示例公司"))

    def test_no_candidates_sets_no_match(self):
        self.provider.search_results = []

        query_id = self.service.enqueue("不存在公司", force_refresh=True)
        job = self.wait_for_status(query_id, "no_match")

        self.assertEqual(job["error_code"], "no_match")

    def test_multiple_candidates_wait_for_choice(self):
        self.add_second_candidate()

        query_id = self.service.enqueue("示例公司", force_refresh=True)
        job = self.wait_for_status(query_id, "awaiting_choice")

        self.assertEqual(len(job["candidates"]), 2)
        self.assertIsNone(job["company_id"])

    def test_choose_candidate_continues_same_query(self):
        self.add_second_candidate()
        query_id = self.service.enqueue("示例公司", force_refresh=True)
        self.wait_for_status(query_id, "awaiting_choice")

        self.service.choose(query_id, 1)
        job = self.wait_for_status(query_id, "succeeded")

        self.assertEqual(job["selected_candidate"]["credit_code"], "TEST002")
        self.assertEqual(self.provider.detail_calls, ["https://example.invalid/company/2"])

    def test_login_expiry_during_detail_keeps_existing_company(self):
        existing_id = upsert_company(
            {"name": "示例公司", "credit_code": "TEST001", "status": "存续"}
        )
        self.provider.detail_error = ProviderNeedsLogin()

        query_id = self.service.enqueue("示例公司", force_refresh=True)
        job = self.wait_for_status(query_id, "needs_login")

        self.assertEqual(job["error_code"], "login_required")
        self.assertEqual(get_company(existing_id)["status"], "存续")

    def test_parser_failure_keeps_existing_company(self):
        existing_id = upsert_company(
            {"name": "示例公司", "credit_code": "TEST001", "status": "存续"}
        )
        self.provider.detail_error = PageChangedError("changed")

        query_id = self.service.enqueue("示例公司", force_refresh=True)
        job = self.wait_for_status(query_id, "failed")

        self.assertEqual(job["error_code"], "page_changed")
        self.assertEqual(get_company(existing_id)["status"], "存续")

    def test_retry_requeues_failed_query(self):
        self.provider.search_results = []
        query_id = self.service.enqueue("示例公司", force_refresh=True)
        self.wait_for_status(query_id, "no_match")
        self.provider.search_results = [
            {
                "name": "示例公司",
                "status": "存续",
                "legal_representative": "张三",
                "region": "上海市",
                "credit_code": "TEST001",
                "url": "https://example.invalid/company/1",
            }
        ]

        self.service.retry(query_id)
        job = self.wait_for_status(query_id, "succeeded")

        self.assertIsNotNone(job["company_id"])

    def test_open_login_uses_same_worker_thread_as_search(self):
        query_id = self.service.enqueue("示例公司", force_refresh=True)
        self.wait_for_status(query_id, "succeeded")

        self.service.open_login()

        self.assertEqual(self.provider.login_calls, 1)
        self.assertEqual(self.provider.login_thread, self.provider.search_thread)

    def test_shutdown_closes_provider_on_worker_thread(self):
        query_id = self.service.enqueue("示例公司", force_refresh=True)
        self.wait_for_status(query_id, "succeeded")

        self.service.shutdown()

        self.assertEqual(self.provider.close_thread, self.provider.search_thread)


if __name__ == "__main__":
    unittest.main()
