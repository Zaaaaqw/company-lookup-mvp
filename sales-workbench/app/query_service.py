import queue
import threading

from .db import create_query, find_company_by_name, get_query, update_query, upsert_company
from .parser import PageChangedError
from .provider import ProviderNeedsLogin, ProviderNoMatch, ProviderTimeout


class QueryService:
    def __init__(self, app, provider):
        self.app = app
        self.provider = provider
        self._queue = queue.Queue()
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._worker, name="company-query", daemon=True)
        self._thread.start()

    def enqueue(self, query: str, force_refresh: bool = False) -> int:
        query_id = create_query(query)
        if not force_refresh:
            company = find_company_by_name(query)
            if self._company_is_complete(company):
                update_query(query_id, status="succeeded", company_id=company["id"])
                return query_id
        self._queue.put(("search", query_id, None))
        return query_id

    def choose(self, query_id: int, candidate_index: int) -> None:
        job = get_query(query_id)
        if job is None or job["status"] != "awaiting_choice":
            raise ValueError("查询任务当前不接受候选选择")
        if candidate_index < 0 or candidate_index >= len(job["candidates"]):
            raise ValueError("候选序号超出范围")
        candidate = job["candidates"][candidate_index]
        update_query(query_id, status="queued", selected_candidate=candidate)
        self._queue.put(("detail", query_id, candidate))

    def retry(self, query_id: int) -> None:
        job = get_query(query_id)
        if job is None:
            raise ValueError("查询任务不存在")
        update_query(
            query_id,
            status="queued",
            candidates=[],
            selected_candidate={},
            company_id=None,
            error_code="",
            error_message="",
            diagnostic_path="",
        )
        self._queue.put(("search", query_id, None))

    def open_login(self) -> None:
        done = threading.Event()
        errors = []
        self._queue.put(("login", done, errors))
        done.wait()
        if errors:
            raise errors[0]

    def shutdown(self) -> None:
        if self._stopping.is_set():
            return
        self._stopping.set()
        self._queue.put(None)
        self._thread.join(timeout=2)

    def _worker(self) -> None:
        try:
            while not self._stopping.is_set():
                task = self._queue.get()
                if task is None:
                    return
                operation, query_id, candidate = task
                if operation == "login":
                    try:
                        self.provider.open_login()
                    except Exception as error:
                        candidate.append(error)
                    finally:
                        query_id.set()
                    continue
                with self.app.app_context():
                    try:
                        if operation == "search":
                            self._search(query_id)
                        else:
                            self._details(query_id, candidate)
                    except ProviderNeedsLogin as error:
                        self._set_error(query_id, "needs_login", "login_required", str(error))
                    except ProviderNoMatch as error:
                        self._set_error(query_id, "no_match", "no_match", str(error))
                    except ProviderTimeout as error:
                        self._set_error(query_id, "failed", "timeout", str(error))
                    except PageChangedError:
                        self._set_error(
                            query_id,
                            "failed",
                            "page_changed",
                            "页面结构发生变化，请更新解析规则",
                        )
                    except Exception:
                        self._set_error(query_id, "failed", "query_failed", "查询失败，请稍后重试")
        finally:
            self.provider.close()

    def _search(self, query_id: int) -> None:
        job = get_query(query_id)
        update_query(query_id, status="running", error_code="", error_message="")
        candidates = self.provider.search(job["query"])
        if not candidates:
            raise ProviderNoMatch("未找到匹配企业")
        if len(candidates) > 1:
            update_query(query_id, status="awaiting_choice", candidates=candidates)
            return
        update_query(query_id, candidates=candidates, selected_candidate=candidates[0])
        self._details(query_id, candidates[0])

    def _details(self, query_id: int, candidate: dict) -> None:
        update_query(query_id, status="running", selected_candidate=candidate)
        company = self.provider.fetch_details(candidate["url"])
        if not self._company_is_complete(company):
            raise PageChangedError("Company details are incomplete")
        company_id = upsert_company(company)
        update_query(
            query_id,
            status="succeeded",
            company_id=company_id,
            error_code="",
            error_message="",
        )

    @staticmethod
    def _company_is_complete(company) -> bool:
        return bool(
            company
            and (company.get("name") or "").strip()
            and (company.get("credit_code") or "").strip()
            and (company.get("business_scope") or "").strip()
        )

    @staticmethod
    def _set_error(query_id: int, status: str, code: str, message: str) -> None:
        update_query(query_id, status=status, error_code=code, error_message=message)
