import threading
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from app.ai_client import ALLOWED_COMPANY_FIELDS, AIClientError
from app.ai_service import AIAnalysisService, FAILED_MESSAGE
from app.db import (
    create_ai_run,
    get_db,
    get_ai_analysis,
    get_ai_run,
    get_company,
    init_db,
    save_ai_analysis,
    update_ai_run,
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

        retry_run_id = service.enqueue(self.company_id)
        service.wait_until_idle(timeout=2)
        self.assertNotEqual(retry_run_id, run_id)
        self.assertEqual(get_ai_run(retry_run_id)["status"], "failed")

    def test_missing_key_persists_settings_guidance(self):
        analyzer_calls = []
        service = self.make_service(
            lambda *_args: analyzer_calls.append(True),
            key_loader=lambda _data_dir: None,
        )

        run_id = service.enqueue(self.company_id)
        service.wait_until_idle(timeout=2)

        self.assertEqual(get_ai_run(run_id)["status"], "failed")
        self.assertEqual(
            get_ai_run(run_id)["error_message"],
            "请先在 AI 设置中保存 DeepSeek API Key",
        )
        self.assertEqual(analyzer_calls, [])

    def test_known_client_errors_are_persisted_for_the_run(self):
        for public_message in (
            "DeepSeek API Key 无效",
            "DeepSeek 请求过于频繁，请稍后重试",
        ):
            with self.subTest(public_message=public_message):
                def reject(*_args, message=public_message):
                    raise AIClientError(message)

                service = self.make_service(reject)
                run_id = service.enqueue(self.company_id)
                service.wait_until_idle(timeout=2)

                self.assertEqual(get_ai_run(run_id)["status"], "failed")
                self.assertEqual(get_ai_run(run_id)["error_message"], public_message)

    def test_unknown_client_error_is_sanitized_before_persistence(self):
        leaked = "sk-private low-level response body"

        def reject(*_args):
            raise AIClientError(leaked)

        service = self.make_service(reject)
        run_id = service.enqueue(self.company_id)
        service.wait_until_idle(timeout=2)

        self.assertEqual(get_ai_run(run_id)["error_message"], FAILED_MESSAGE)
        self.assertNotIn("sk-private", get_ai_run(run_id)["error_message"])
        self.assertNotIn("response body", get_ai_run(run_id)["error_message"])

    def test_succeeded_update_failure_rolls_back_analysis_then_marks_run_failed(self):
        existing = {
            "business_summary": "事务前摘要",
            "potential_needs": [],
            "recommendations": [],
            "sales_questions": [],
            "disclaimer": "仅供参考",
        }
        save_ai_analysis(self.company_id, "old-model", existing)
        get_db().executescript(
            """CREATE TRIGGER reject_succeeded_run
               BEFORE UPDATE OF status ON ai_analysis_runs
               WHEN NEW.status = 'succeeded'
               BEGIN
                   SELECT RAISE(FAIL, 'simulated succeeded update failure');
               END;"""
        )
        get_db().commit()
        latest = {**existing, "business_summary": "不得提交的新摘要"}
        service = self.make_service(lambda _key, _company, _catalog: latest)

        run_id = service.enqueue(self.company_id)
        service.wait_until_idle(timeout=2)

        self.assertEqual(get_ai_run(run_id)["status"], "failed")
        self.assertEqual(get_ai_analysis(self.company_id)["result"], existing)

    def test_status_write_failures_do_not_kill_the_only_worker(self):
        other_company_id = upsert_company({"name": "另一家分析公司"})
        result = {
            "business_summary": "第二项成功",
            "potential_needs": [],
            "recommendations": [],
            "sales_questions": [],
            "disclaimer": "仅供参考",
        }
        service = self.make_service(lambda _key, _company, _catalog: result)
        first_run = []
        real_update = update_ai_run

        def unreliable_update(run_id, **fields):
            if not first_run:
                first_run.append(run_id)
            if run_id == first_run[0]:
                raise RuntimeError("sk-secret database detail")
            return real_update(run_id, **fields)

        with patch("app.ai_service.update_ai_run", side_effect=unreliable_update):
            failed_run_id = service.enqueue(self.company_id)
            succeeded_run_id = service.enqueue(other_company_id)
            service.wait_until_idle(timeout=2)

        self.assertEqual(first_run, [failed_run_id])
        self.assertEqual(get_ai_run(failed_run_id)["status"], "queued")
        self.assertEqual(get_ai_run(succeeded_run_id)["status"], "succeeded")

        retry_run_id = service.enqueue(self.company_id)
        service.wait_until_idle(timeout=2)
        self.assertNotEqual(retry_run_id, failed_run_id)
        self.assertEqual(get_ai_run(retry_run_id)["status"], "succeeded")

    def test_concurrent_enqueue_for_same_company_coalesces_to_one_run(self):
        started = threading.Event()
        release = threading.Event()
        analyzer_calls = []

        def analyzer(_key, company, _catalog):
            analyzer_calls.append(company["name"])
            started.set()
            release.wait(timeout=2)
            return {
                "business_summary": "摘要",
                "potential_needs": [],
                "recommendations": [],
                "sales_questions": [],
                "disclaimer": "仅供参考",
            }

        service = self.make_service(analyzer)
        first_id = service.enqueue(self.company_id)
        self.assertTrue(started.wait(timeout=1))
        self.assertEqual(service.enqueue(self.company_id), first_id)
        run_ids = []

        def enqueue_again():
            with self.app.app_context():
                run_ids.append(service.enqueue(self.company_id))

        threads = [threading.Thread(target=enqueue_again) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=1)
        try:
            self.assertTrue(all(not thread.is_alive() for thread in threads))
            self.assertEqual(run_ids, [first_id] * 6)
            count = get_db().execute(
                "SELECT COUNT(*) FROM ai_analysis_runs WHERE company_id = ?",
                (self.company_id,),
            ).fetchone()[0]
            self.assertEqual(count, 1)
        finally:
            release.set()
            service.wait_until_idle(timeout=2)

        self.assertEqual(analyzer_calls, ["分析示例公司"])

    def test_different_companies_have_independent_active_runs(self):
        other_company_id = upsert_company({"name": "独立分析公司"})
        analyzed = []

        def analyzer(_key, company, _catalog):
            analyzed.append(company["name"])
            return {
                "business_summary": "摘要",
                "potential_needs": [],
                "recommendations": [],
                "sales_questions": [],
                "disclaimer": "仅供参考",
            }

        service = self.make_service(analyzer)

        first_id = service.enqueue(self.company_id)
        second_id = service.enqueue(other_company_id)
        service.wait_until_idle(timeout=2)

        self.assertNotEqual(first_id, second_id)
        self.assertCountEqual(analyzed, ["分析示例公司", "独立分析公司"])

    def test_terminal_run_is_released_and_next_enqueue_creates_new_run(self):
        analyzer_calls = []

        def analyzer(_key, _company, _catalog):
            analyzer_calls.append(True)
            return {
                "business_summary": "摘要",
                "potential_needs": [],
                "recommendations": [],
                "sales_questions": [],
                "disclaimer": "仅供参考",
            }

        service = self.make_service(analyzer)

        first_id = service.enqueue(self.company_id)
        service.wait_until_idle(timeout=2)
        second_id = service.enqueue(self.company_id)
        service.wait_until_idle(timeout=2)

        self.assertNotEqual(first_id, second_id)
        self.assertEqual(analyzer_calls, [True, True])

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

    def test_wait_until_idle_includes_a_late_task_without_exceeding_timeout(self):
        other_company_id = upsert_company({"name": "稍后分析公司"})
        first_started = threading.Event()
        release_first = threading.Event()
        second_started = threading.Event()
        release_second = threading.Event()
        call_count = 0

        def analyzer(_api_key, _company, _catalog):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                first_started.set()
                release_first.wait(timeout=2)
            else:
                second_started.set()
                release_second.wait(timeout=2)
            return {
                "business_summary": "摘要",
                "potential_needs": [],
                "recommendations": [],
                "sales_questions": [],
                "disclaimer": "仅供参考",
            }

        service = self.make_service(analyzer)
        service.enqueue(self.company_id)
        self.assertTrue(first_started.wait(timeout=1))
        outcome = []

        def wait_for_idle():
            try:
                service.wait_until_idle(timeout=0.05)
            except Exception as error:
                outcome.append(error)

        waiter = threading.Thread(target=wait_for_idle)
        waiter.start()
        service.enqueue(other_company_id)
        release_first.set()
        self.assertTrue(second_started.wait(timeout=1))
        waiter.join(timeout=0.5)
        try:
            self.assertFalse(waiter.is_alive())
            self.assertEqual(len(outcome), 1)
            self.assertIsInstance(outcome[0], TimeoutError)
        finally:
            release_second.set()
            service.wait_until_idle(timeout=2)

    def test_wait_until_idle_has_no_unbounded_join_race_at_zero_tasks(self):
        release = threading.Event()

        def analyzer(_api_key, _company, _catalog):
            release.wait(timeout=0.2)
            return {
                "business_summary": "摘要",
                "potential_needs": [],
                "recommendations": [],
                "sales_questions": [],
                "disclaimer": "仅供参考",
            }

        service = self.make_service(analyzer)
        original_join = service._queue.join

        def unsafe_join_window():
            service.enqueue(self.company_id)
            return original_join()

        started = time.monotonic()
        try:
            with patch.object(service._queue, "join", side_effect=unsafe_join_window):
                service.wait_until_idle(timeout=0.02)
            self.assertLess(time.monotonic() - started, 0.1)
        finally:
            release.set()
            service.wait_until_idle(timeout=2)

    def test_enqueue_after_shutdown_is_rejected_without_creating_run(self):
        service = self.make_service(lambda _key, _company, _catalog: {})
        service.shutdown()
        before = get_db().execute("SELECT COUNT(*) FROM ai_analysis_runs").fetchone()[0]

        with self.assertRaisesRegex(RuntimeError, "shut down"):
            service.enqueue(self.company_id)

        after = get_db().execute("SELECT COUNT(*) FROM ai_analysis_runs").fetchone()[0]
        self.assertEqual(after, before)

    def test_enqueue_and_shutdown_are_serialized_without_waiting_under_lock(self):
        result = {
            "business_summary": "竞态任务已处理",
            "potential_needs": [],
            "recommendations": [],
            "sales_questions": [],
            "disclaimer": "仅供参考",
        }
        service = self.make_service(lambda _key, _company, _catalog: result)
        entered_create = threading.Event()
        release_create = threading.Event()
        shutdown_started = threading.Event()
        run_ids = []
        errors = []

        def blocked_create(company_id):
            entered_create.set()
            release_create.wait(timeout=2)
            return create_ai_run(company_id)

        def enqueue_from_request_thread():
            try:
                with self.app.app_context():
                    run_ids.append(service.enqueue(self.company_id))
            except Exception as error:
                errors.append(error)

        def shutdown_service():
            shutdown_started.set()
            service.shutdown()

        with patch("app.ai_service.create_ai_run", side_effect=blocked_create):
            enqueue_thread = threading.Thread(target=enqueue_from_request_thread)
            enqueue_thread.start()
            self.assertTrue(entered_create.wait(timeout=1))
            shutdown_thread = threading.Thread(target=shutdown_service)
            shutdown_thread.start()
            self.assertTrue(shutdown_started.wait(timeout=1))
            time.sleep(0.03)
            try:
                self.assertTrue(shutdown_thread.is_alive())
            finally:
                release_create.set()
                enqueue_thread.join(timeout=1)
                shutdown_thread.join(timeout=2)

        self.assertEqual(errors, [])
        self.assertEqual(len(run_ids), 1)
        self.assertEqual(get_ai_run(run_ids[0])["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()
