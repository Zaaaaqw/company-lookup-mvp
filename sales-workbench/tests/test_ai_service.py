import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from app.ai_client import ALLOWED_COMPANY_FIELDS
from app.ai_service import AIAnalysisService
from app.db import (
    get_ai_analysis,
    get_ai_run,
    get_company,
    init_db,
    save_ai_analysis,
    upsert_company,
)


class AIAnalysisServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(Path(self.temp_dir.name) / "workbench.db"),
                "DATA_DIR": self.temp_dir.name,
            }
        )
        self.context = self.app.app_context()
        self.context.push()
        init_db()
        self.company_id = upsert_company(
            {
                "name": "分析示例公司",
                "industry": "制造业",
                "business_scope": "电气设备制造",
                "company_size": "100-499人",
                "phone": "1380013" + "8000",
                "email": "secret@example.invalid",
                "address": "敏感地址",
            }
        )
        self.services = []

    def tearDown(self):
        for service in self.services:
            service.shutdown()
        self.context.pop()
        self.temp_dir.cleanup()

    def make_service(self, analyzer, key_loader=None, catalog_loader=None):
        service = AIAnalysisService(
            self.app,
            analyzer=analyzer,
            key_loader=key_loader or (lambda _data_dir: "sk-test-secret"),
            catalog_loader=catalog_loader or (lambda: [{"name": "产品A"}]),
        )
        self.services.append(service)
        return service

    def test_success_saves_result_marks_run_succeeded_and_uses_worker_only(self):
        main_thread = threading.get_ident()
        calls = {}
        result = {
            "business_summary": "示例摘要",
            "potential_needs": [],
            "recommendations": [],
            "sales_questions": [],
            "disclaimer": "仅供参考",
        }

        def key_loader(data_dir):
            calls["key"] = (threading.get_ident(), data_dir)
            return "sk-test-secret"

        def catalog_loader():
            calls["catalog"] = threading.get_ident()
            return [{"name": "产品A"}]

        def analyzer(api_key, company, catalog):
            calls["analyze"] = (threading.get_ident(), api_key, company, catalog)
            return result

        original_get_company = get_company

        def company_loader(company_id):
            calls["company"] = threading.get_ident()
            return original_get_company(company_id)

        service = self.make_service(analyzer, key_loader, catalog_loader)
        with patch("app.ai_service.get_company", side_effect=company_loader):
            run_id = service.enqueue(self.company_id)
            self.assertEqual(get_ai_run(run_id)["status"], "queued")
            service.wait_until_idle(timeout=2)

        run = get_ai_run(run_id)
        analysis = get_ai_analysis(self.company_id)
        self.assertEqual(run["status"], "succeeded")
        self.assertEqual(run["error_message"], "")
        self.assertEqual(analysis["result"]["business_summary"], "示例摘要")
        self.assertEqual(set(calls["analyze"][2]), set(ALLOWED_COMPANY_FIELDS))
        self.assertNotIn("phone", calls["analyze"][2])
        self.assertNotIn("email", calls["analyze"][2])
        self.assertNotIn("address", calls["analyze"][2])
        worker_ids = {
            calls["key"][0],
            calls["catalog"],
            calls["company"],
            calls["analyze"][0],
        }
        self.assertEqual(len(worker_ids), 1)
        self.assertNotIn(main_thread, worker_ids)

    def test_failure_marks_only_new_run_and_preserves_last_success(self):
        existing = {
            "business_summary": "保留摘要",
            "potential_needs": [],
            "recommendations": [],
            "sales_questions": [],
            "disclaimer": "仅供参考",
        }
        save_ai_analysis(self.company_id, "old-model", existing)

        def analyzer(_api_key, _company, _catalog):
            raise RuntimeError("sk-leaked-secret low-level socket detail")

        service = self.make_service(analyzer)
        run_id = service.enqueue(self.company_id)
        service.wait_until_idle(timeout=2)

        run = get_ai_run(run_id)
        self.assertEqual(run["status"], "failed")
        self.assertNotIn("sk-leaked-secret", run["error_message"])
        self.assertNotIn("socket", run["error_message"])
        self.assertEqual(get_ai_analysis(self.company_id)["result"], existing)

    def test_each_enqueue_creates_a_distinct_run(self):
        service = self.make_service(lambda _key, _company, _catalog: {
            "business_summary": "摘要",
            "potential_needs": [],
            "recommendations": [],
            "sales_questions": [],
            "disclaimer": "仅供参考",
        })

        first_id = service.enqueue(self.company_id)
        second_id = service.enqueue(self.company_id)
        service.wait_until_idle(timeout=2)

        self.assertNotEqual(first_id, second_id)
        self.assertEqual(get_ai_run(first_id)["status"], "succeeded")
        self.assertEqual(get_ai_run(second_id)["status"], "succeeded")

    def test_default_dependencies_are_resolved_when_service_is_created(self):
        result = {
            "business_summary": "已替换依赖",
            "potential_needs": [],
            "recommendations": [],
            "sales_questions": [],
            "disclaimer": "仅供参考",
        }
        with patch("app.ai_service.load_api_key", return_value="sk-test"), patch(
            "app.ai_service.load_product_catalog", return_value=[]
        ), patch("app.ai_service.analyze_company", return_value=result):
            service = AIAnalysisService(self.app)
            self.services.append(service)
            run_id = service.enqueue(self.company_id)
            service.wait_until_idle(timeout=2)

        self.assertEqual(get_ai_run(run_id)["status"], "succeeded")
        self.assertEqual(get_ai_analysis(self.company_id)["result"], result)

    def test_wait_until_idle_times_out_while_worker_is_blocked(self):
        release = threading.Event()

        def analyzer(_api_key, _company, _catalog):
            release.wait(timeout=2)
            return {
                "business_summary": "摘要",
                "potential_needs": [],
                "recommendations": [],
                "sales_questions": [],
                "disclaimer": "仅供参考",
            }

        service = self.make_service(analyzer)
        service.enqueue(self.company_id)
        try:
            with self.assertRaises(TimeoutError):
                service.wait_until_idle(timeout=0.01)
        finally:
            release.set()
            service.wait_until_idle(timeout=2)


if __name__ == "__main__":
    unittest.main()
