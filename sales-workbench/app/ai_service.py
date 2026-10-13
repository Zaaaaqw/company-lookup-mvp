import queue
import threading
import time
from pathlib import Path

from .ai_client import (
    ALLOWED_COMPANY_FIELDS,
    GENERIC_ERROR_MESSAGE,
    MODEL,
    analyze_company,
    public_error_message,
)
from .db import (
    complete_ai_analysis_run,
    create_ai_run,
    get_company,
    update_ai_run,
)
from .product_catalog import load_product_catalog
from .secrets import load_api_key


FAILED_MESSAGE = GENERIC_ERROR_MESSAGE
MISSING_KEY_MESSAGE = "请先在 AI 设置中保存 DeepSeek API Key"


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
        self._lifecycle_lock = threading.Lock()
        self._active_runs = {}
        self._thread = threading.Thread(
            target=self._worker, name="company-ai-analysis", daemon=True
        )
        self._thread.start()

    def enqueue(self, company_id: int) -> int:
        with self._lifecycle_lock:
            if self._stopping.is_set():
                raise RuntimeError("AI analysis service is shut down")
            active_run_id = self._active_runs.get(company_id)
            if active_run_id is not None:
                return active_run_id
            run_id = create_ai_run(company_id)
            self._active_runs[company_id] = run_id
            self._queue.put((run_id, company_id))
        return run_id

    def wait_until_idle(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        with self._queue.all_tasks_done:
            while self._queue.unfinished_tasks:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("AI analysis queue did not become idle")
                self._queue.all_tasks_done.wait(remaining)

    def shutdown(self) -> None:
        with self._lifecycle_lock:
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
                try:
                    with self.app.app_context():
                        self._analyze(run_id, company_id)
                except Exception:
                    pass
                finally:
                    with self._lifecycle_lock:
                        if self._active_runs.get(company_id) == run_id:
                            self._active_runs.pop(company_id)
            finally:
                self._queue.task_done()

    def _analyze(self, run_id: int, company_id: int) -> None:
        try:
            update_ai_run(run_id, status="running", error_message="")
            company = get_company(company_id)
            if company is None:
                raise ValueError("company missing")
            safe_company = {
                field: company.get(field, "") for field in ALLOWED_COMPANY_FIELDS
            }
            api_key = self._key_loader(Path(self.app.config["DATA_DIR"]))
            if not api_key:
                update_ai_run(
                    run_id, status="failed", error_message=MISSING_KEY_MESSAGE
                )
                return
            catalog = self._catalog_loader()
            result = self._analyzer(api_key, safe_company, catalog)
            complete_ai_analysis_run(run_id, company_id, MODEL, result)
        except Exception as error:
            try:
                update_ai_run(
                    run_id,
                    status="failed",
                    error_message=public_error_message(error),
                )
            except Exception:
                pass
