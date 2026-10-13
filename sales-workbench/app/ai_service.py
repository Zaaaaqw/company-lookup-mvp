import queue
import threading
import time
from pathlib import Path

from .ai_client import ALLOWED_COMPANY_FIELDS, MODEL, analyze_company
from .db import (
    create_ai_run,
    get_company,
    save_ai_analysis,
    update_ai_run,
)
from .product_catalog import load_product_catalog
from .secrets import load_api_key


FAILED_MESSAGE = "AI 分析失败，请稍后重试"


class AIAnalysisService:
    def __init__(
        self,
        app,
        analyzer=None,
        key_loader=None,
        catalog_loader=None,
    ):
        self.app = app
        self._analyzer = analyzer or analyze_company
        self._key_loader = key_loader or load_api_key
        self._catalog_loader = catalog_loader or load_product_catalog
        self._queue = queue.Queue()
        self._stopping = threading.Event()
        self._thread = threading.Thread(
            target=self._worker, name="company-ai-analysis", daemon=True
        )
        self._thread.start()

    def enqueue(self, company_id: int) -> int:
        run_id = create_ai_run(company_id)
        self._queue.put((run_id, company_id))
        return run_id

    def wait_until_idle(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while self._queue.unfinished_tasks:
            if time.monotonic() >= deadline:
                raise TimeoutError("AI analysis queue did not become idle")
            time.sleep(0.01)
        self._queue.join()

    def shutdown(self) -> None:
        if self._stopping.is_set():
            return
        self._stopping.set()
        self._queue.put(None)
        self._thread.join(timeout=2)

    def _worker(self) -> None:
        while True:
            task = self._queue.get()
            try:
                if task is None:
                    return
                run_id, company_id = task
                with self.app.app_context():
                    self._analyze(run_id, company_id)
            finally:
                self._queue.task_done()

    def _analyze(self, run_id: int, company_id: int) -> None:
        update_ai_run(run_id, status="running", error_message="")
        try:
            company = get_company(company_id)
            if company is None:
                raise ValueError("company missing")
            safe_company = {
                field: company.get(field, "") for field in ALLOWED_COMPANY_FIELDS
            }
            api_key = self._key_loader(Path(self.app.config["DATA_DIR"]))
            if not api_key:
                raise ValueError("API key missing")
            catalog = self._catalog_loader()
            result = self._analyzer(api_key, safe_company, catalog)
            save_ai_analysis(company_id, MODEL, result)
            update_ai_run(run_id, status="succeeded", error_message="")
        except Exception:
            update_ai_run(run_id, status="failed", error_message=FAILED_MESSAGE)
