# 企业查询工作台 MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 构建一个只在当前 Windows 电脑运行的本地工作台，输入公司名称后复用本机浏览器登录状态查询企业信息、处理同名候选并保存客户档案。

**Architecture:** Flask 仅监听 `127.0.0.1`，标准库 `sqlite3` 保存企业和查询任务，单线程队列串行调用 Playwright。页面解析与浏览器控制分开，自动测试使用脱敏 HTML 和假 Provider，不访问真实网站。

**Tech Stack:** Python 3.9、Flask 2.2.5、Playwright 1.58.0、SQLite、原生 HTML/CSS/JavaScript、`unittest`

**Spec:** `docs/superpowers/specs/2026-10-12-company-lookup-mvp-design.md`

## Global Constraints

- 服务只监听 `127.0.0.1`，不开放局域网访问。
- 单机、单用户、单浏览器会话、查询任务串行执行。
- 账号密码不写入代码、数据库、日志或配置文件。
- `sales-workbench/data/`、浏览器状态和诊断截图必须被 Git 忽略。
- 自动测试不访问真实企业信息网站。
- 仅提取当前登录账号在页面中可见的字段。
- 保持 Python 3.9 兼容，不使用 `X | None` 类型语法。
- 不增加前端框架、ORM、任务队列或云服务。
- 除特别说明外，所有 Python 测试命令都从 `sales-workbench/` 目录运行。

## Review Focus

- 空字符串和纯空白企业名应返回字段错误，且不创建查询任务；由 Task 4 的 `test_empty_query_is_rejected_without_job` 固定。
- 缺少统一社会信用代码的重复企业应按标准化全称更新，不产生重复档案；由 Task 1 的 `test_upsert_deduplicates_normalized_name_without_credit_code` 固定。
- 多候选搜索不得自动猜测，应进入 `awaiting_choice`；由 Task 3 的 `test_multiple_candidates_wait_for_choice` 固定。
- 获取详情时登录状态失效应进入 `needs_login`，而不是覆盖旧数据；由 Task 3 的 `test_login_expiry_during_detail_keeps_existing_company` 固定。
- 页面结构变化导致关键字段缺失时应保存诊断但保留原成功档案；由 Task 2 的 `test_changed_detail_page_raises_page_changed` 和 Task 3 的 `test_parser_failure_keeps_existing_company` 固定。

---

## File Structure

```text
sales-workbench/
├─ app/
│  ├─ __init__.py          # Flask app factory and dependency wiring
│  ├─ __main__.py          # Local server entrypoint
│  ├─ db.py                # SQLite schema and queries
│  ├─ parser.py            # Search/detail HTML parsing
│  ├─ provider.py          # Playwright login, search and detail navigation
│  ├─ query_service.py     # Serial background workflow
│  ├─ web.py               # HTTP routes and JSON validation
│  ├─ templates/
│  │  ├─ index.html        # Search, recent companies and job state
│  │  └─ company.html      # Company detail
│  └─ static/
│     ├─ app.css           # Reference workbench visual style
│     └─ app.js            # Submit, poll, select and retry behavior
├─ tests/
│  ├─ __init__.py
│  ├─ fixtures/
│  │  ├─ search-results.html
│  │  ├─ company-detail.html
│  │  └─ changed-detail.html
│  ├─ test_db.py
│  ├─ test_parser.py
│  ├─ test_provider.py
│  ├─ test_query_service.py
│  ├─ test_web.py
│  └─ test_runtime.py
├─ data/                   # Runtime only; ignored
├─ requirements.txt
├─ README.md
├─ .gitignore
└─ 启动工作台.bat
```

### Task 1: Local app foundation and persistence

**Files:**
- Create: `sales-workbench/app/__init__.py`
- Create: `sales-workbench/app/db.py`
- Create: `sales-workbench/tests/__init__.py`
- Create: `sales-workbench/tests/test_db.py`
- Create: `sales-workbench/requirements.txt`
- Create: `sales-workbench/.gitignore`

**Interfaces:**
- Produces: `create_app(config: Optional[dict] = None) -> Flask`
- Produces: `init_db() -> None`
- Produces: `upsert_company(company: dict) -> int`
- Produces: `get_company(company_id: int) -> Optional[dict]`
- Produces: `find_company_by_name(name: str) -> Optional[dict]`
- Produces: `list_recent_companies(limit: int = 10) -> list`
- Produces: `create_query(query: str) -> int`, `get_query(query_id: int) -> Optional[dict]`, `update_query(query_id: int, **fields) -> None`

- [ ] **Step 1: Write failing persistence tests**

Add tests for schema creation, JSON round trips, credit-code upsert, normalized-name fallback, recent ordering and query status updates. Include:

```python
def test_upsert_deduplicates_normalized_name_without_credit_code(self):
    first = upsert_company({"name": " 示例科技（上海）有限公司 ", "status": "存续"})
    second = upsert_company({"name": "示例科技(上海)有限公司", "status": "在营"})
    self.assertEqual(first, second)
    self.assertEqual(get_company(first)["status"], "在营")
```

- [ ] **Step 2: Run the tests and verify failure**

Run: `python -m unittest tests.test_db -v`

Expected: import failure because `sales-workbench/app/db.py` does not exist.

- [ ] **Step 3: Implement the Flask factory and SQLite functions**

Use `sqlite3.Row`, one connection per Flask application context and inline `CREATE TABLE IF NOT EXISTS` statements. Store JSON fields as UTF-8 JSON strings. Normalize fallback names by trimming whitespace and converting full-width parentheses to ASCII before comparison.

- [ ] **Step 4: Add runtime exclusions and pinned dependencies**

`requirements.txt` contains only `Flask==2.2.5` and `playwright==1.58.0`. `.gitignore` excludes `data/`, `*.db`, browser state, diagnostics, `__pycache__/` and `.venv/`.

- [ ] **Step 5: Run persistence tests**

Run: `python -m unittest tests.test_db -v`

Expected: all persistence tests pass.

- [ ] **Step 6: Commit**

```bash
git add sales-workbench/app/__init__.py sales-workbench/app/db.py sales-workbench/tests/__init__.py sales-workbench/tests/test_db.py sales-workbench/requirements.txt sales-workbench/.gitignore
git commit -m "feat: add local company data store"
```

### Task 2: Page parsing and provider error classification

**Files:**
- Create: `sales-workbench/app/parser.py`
- Create: `sales-workbench/tests/fixtures/search-results.html`
- Create: `sales-workbench/tests/fixtures/company-detail.html`
- Create: `sales-workbench/tests/fixtures/changed-detail.html`
- Create: `sales-workbench/tests/test_parser.py`

**Interfaces:**
- Produces: `parse_search_results(html: str) -> list`
- Produces: `parse_company_detail(html: str, source_url: str) -> dict`
- Produces: `PageChangedError(ValueError)`
- Candidate keys: `name`, `status`, `legal_representative`, `region`, `credit_code`, `url`
- Company keys match the `companies` fields defined in the spec.

- [ ] **Step 1: Add sanitized semantic HTML fixtures**

Fixtures contain only invented company names and values. Keep the label/value structure needed by the parser and remove account identifiers, cookies, scripts and unrelated page text.

- [ ] **Step 2: Write failing parser tests**

Test zero, one and multiple search candidates; complete detail parsing; missing optional fields; and changed markup. Include:

```python
def test_changed_detail_page_raises_page_changed(self):
    with self.assertRaises(PageChangedError):
        parse_company_detail(load_fixture("changed-detail.html"), "https://example.invalid/company/1")
```

The parser considers the page changed when both enterprise name and unified credit code are absent.

- [ ] **Step 3: Run the tests and verify failure**

Run: `python -m unittest tests.test_parser -v`

Expected: import failure because `sales-workbench/app/parser.py` does not exist.

- [ ] **Step 4: Implement semantic label parsing**

Use `html.parser.HTMLParser` from the standard library. Prefer visible Chinese field labels and company-detail links over generated CSS class names. Optional fields return empty strings; JSON fields return empty arrays or objects.

- [ ] **Step 5: Run parser tests**

Run: `python -m unittest tests.test_parser -v`

Expected: all parser tests pass.

- [ ] **Step 6: Commit**

```bash
git add sales-workbench/app/parser.py sales-workbench/tests/fixtures sales-workbench/tests/test_parser.py
git commit -m "feat: parse company search pages"
```

### Task 3: Playwright provider and serial query workflow

**Files:**
- Create: `sales-workbench/app/provider.py`
- Create: `sales-workbench/app/query_service.py`
- Create: `sales-workbench/tests/test_provider.py`
- Create: `sales-workbench/tests/test_query_service.py`
- Modify: `sales-workbench/app/__init__.py`

**Interfaces:**
- Produces: `ProviderNeedsLogin(RuntimeError)`, `ProviderNoMatch(RuntimeError)`, `ProviderTimeout(RuntimeError)`
- Produces: `EnterpriseProvider(profile_dir: Path, diagnostics_dir: Path, headless: bool = True)`
- Produces: `EnterpriseProvider.search(query: str) -> list`
- Produces: `EnterpriseProvider.fetch_details(url: str) -> dict`
- Produces: `EnterpriseProvider.open_login() -> None`
- Produces: `QueryService.enqueue(query: str, force_refresh: bool = False) -> int`
- Produces: `QueryService.choose(query_id: int, candidate_index: int) -> None`
- Produces: `QueryService.retry(query_id: int) -> None`
- Produces: `QueryService.shutdown() -> None`
- Consumes: Task 1 database functions and Task 2 parsers.

- [ ] **Step 1: Write failing provider classification tests**

Use `unittest.mock` page objects to test login URL detection, verification-page detection, timeout conversion, diagnostic screenshot creation and browser cleanup. No test opens a real browser or network connection.

- [ ] **Step 2: Write failing workflow tests**

Use a fake provider and a temporary database. Cover cache hits, success, no match, multi-candidate selection, login expiry and parser failure. Include:

```python
def test_multiple_candidates_wait_for_choice(self):
    query_id = self.service.enqueue("示例公司")
    job = wait_for_status(query_id, "awaiting_choice")
    self.assertEqual(len(job["candidates"]), 2)
    self.assertIsNone(job["company_id"])
```

```python
def test_login_expiry_during_detail_keeps_existing_company(self):
    existing_id = upsert_company({"name": "示例公司", "credit_code": "TEST001", "status": "存续"})
    self.provider.detail_error = ProviderNeedsLogin()
    query_id = self.service.enqueue("示例公司", force_refresh=True)
    self.assertEqual(wait_terminal(query_id)["status"], "needs_login")
    self.assertEqual(get_company(existing_id)["status"], "存续")
```

Add `test_parser_failure_keeps_existing_company` with the same non-overwrite assertion.

- [ ] **Step 3: Run the tests and verify failure**

Run: `python -m unittest tests.test_provider tests.test_query_service -v`

Expected: import failures for `provider.py` and `query_service.py`.

- [ ] **Step 4: Implement the Playwright provider**

Use one persistent Chromium context rooted at `data/browser-profile`. Search through the visible site search input, parse `page.content()`, and classify redirects or verification text as `ProviderNeedsLogin`. `open_login()` first closes any headless context, then opens a headed context against the same profile. Save a screenshot only for unexpected failures. Never log page HTML, cookies or headers.

- [ ] **Step 5: Implement the serial query service**

Use `queue.Queue` and one daemon `threading.Thread`. Cache lookup happens before enqueue unless `force_refresh=True`. Write company data only after full detail parsing succeeds. Candidate choice reuses the same query record and places its selected URL back on the serial queue.

- [ ] **Step 6: Wire the service into `create_app`**

Allow tests to inject `QUERY_SERVICE`; production creates one provider and one query service. Register shutdown through `atexit`.

- [ ] **Step 7: Run provider and workflow tests**

Run: `python -m unittest tests.test_provider tests.test_query_service -v`

Expected: all tests pass without network access.

- [ ] **Step 8: Commit**

```bash
git add sales-workbench/app/provider.py sales-workbench/app/query_service.py sales-workbench/app/__init__.py sales-workbench/tests/test_provider.py sales-workbench/tests/test_query_service.py
git commit -m "feat: add background company lookup"
```

### Task 4: Local web interface and API

**Files:**
- Create: `sales-workbench/app/web.py`
- Create: `sales-workbench/app/templates/index.html`
- Create: `sales-workbench/app/templates/company.html`
- Create: `sales-workbench/app/static/app.css`
- Create: `sales-workbench/app/static/app.js`
- Create: `sales-workbench/tests/test_web.py`
- Modify: `sales-workbench/app/__init__.py`

**Interfaces:**
- Produces: `GET /`
- Produces: `POST /api/queries` with JSON `{query: str, force_refresh?: bool}`
- Produces: `GET /api/queries/<int:query_id>`
- Produces: `POST /api/queries/<int:query_id>/select` with `{candidate_index: int}`
- Produces: `POST /api/queries/<int:query_id>/retry`
- Produces: `POST /api/login`
- Produces: `GET /companies/<int:company_id>`
- Consumes: Task 1 database functions and Task 3 `QueryService`.

- [ ] **Step 1: Write failing route tests**

Use Flask's test client and a fake query service. Cover index rendering, recent companies, valid job creation, empty input, candidate bounds, missing jobs, login action and company detail rendering. Include:

```python
def test_empty_query_is_rejected_without_job(self):
    response = self.client.post("/api/queries", json={"query": "   "})
    self.assertEqual(response.status_code, 400)
    self.assertEqual(response.get_json()["field"], "query")
    self.assertEqual(self.service.enqueue_calls, [])
```

- [ ] **Step 2: Run the tests and verify failure**

Run: `python -m unittest tests.test_web -v`

Expected: import failure because `sales-workbench/app/web.py` does not exist.

- [ ] **Step 3: Implement routes and validation**

Return stable JSON containing `id`, `status`, `candidates`, `company_id`, `error_code` and `error_message`. Never return diagnostic filesystem paths or browser state.

- [ ] **Step 4: Implement the two-page UI**

Use semantic form controls, visible focus states, status text with `aria-live`, a candidate table and four company-detail sections. Match the reference's white, light-gray and green desktop style without introducing a component framework.

- [ ] **Step 5: Implement browser-side polling**

Submit once, poll every 1 second while nonterminal, stop on terminal states, render candidate selection for `awaiting_choice`, and expose the login/retry action for `needs_login` or `failed`.

- [ ] **Step 6: Run web tests**

Run: `python -m unittest tests.test_web -v`

Expected: all route tests pass.

- [ ] **Step 7: Commit**

```bash
git add sales-workbench/app/web.py sales-workbench/app/templates sales-workbench/app/static sales-workbench/app/__init__.py sales-workbench/tests/test_web.py
git commit -m "feat: add local company lookup UI"
```

### Task 5: Windows startup, security checks and live calibration

**Files:**
- Create: `sales-workbench/app/__main__.py`
- Create: `sales-workbench/启动工作台.bat`
- Create: `sales-workbench/README.md`
- Create: `sales-workbench/tests/test_runtime.py`
- Modify: `sales-workbench/app/provider.py`
- Modify: `sales-workbench/tests/fixtures/search-results.html`
- Modify: `sales-workbench/tests/fixtures/company-detail.html`

**Interfaces:**
- Produces: `python -m app` entrypoint bound to `127.0.0.1:5123`
- Produces: double-click startup through `启动工作台.bat`
- Consumes: all earlier tasks.

- [ ] **Step 1: Write failing runtime tests**

Assert host and port constants, required ignored paths, absence of credential literals in tracked source, and successful `create_app({"TESTING": True})` startup.

- [ ] **Step 2: Run the tests and verify failure**

Run: `python -m unittest tests.test_runtime -v`

Expected: import or assertion failures because the runtime files do not exist.

- [ ] **Step 3: Implement startup and usage instructions**

The batch file changes to its own directory, installs nothing automatically, and runs `python -m app`. The entrypoint initializes the database, opens the local URL through `webbrowser`, and calls `app.run(host="127.0.0.1", port=5123, debug=False, use_reloader=False)`.

- [ ] **Step 4: Run all automated tests**

Run: `python -m unittest discover -s tests -v`

Expected: all tests pass with no network access.

- [ ] **Step 5: Start the app and verify the local HTTP surface**

Run: `python -m app` from `sales-workbench/`.

Verify: `http://127.0.0.1:5123/` loads, an empty search is rejected, and local fixture/fake-provider mode can complete a query.

- [ ] **Step 6: Perform one headed login and live query calibration**

Open the provider in headed mode, let the user complete login or verification, search one user-chosen company, and compare visible labels with the parser. Update only the semantic label map and sanitized fixtures required by the observed page. Do not save credentials or raw page HTML.

- [ ] **Step 7: Re-run parser and full tests after calibration**

Run: `python -m unittest tests.test_parser -v`

Run: `python -m unittest discover -s tests -v`

Expected: all tests pass.

- [ ] **Step 8: Verify tracked files contain no runtime data**

Run: `git status --short sales-workbench && git ls-files sales-workbench/data`

Expected: no files listed under `sales-workbench/data`; only intentional source changes appear.

- [ ] **Step 9: Commit**

```bash
git add sales-workbench/app/__main__.py sales-workbench/app/provider.py sales-workbench/启动工作台.bat sales-workbench/README.md sales-workbench/tests
git commit -m "feat: finish Windows company lookup MVP"
```

### Task 6: Final verification and handoff

**Files:**
- Modify only files implicated by verification failures.

**Interfaces:**
- Consumes: complete application from Tasks 1–5.

- [ ] **Step 1: Run the complete automated suite from the repository root**

Run from `sales-workbench/`: `python -m unittest discover -s tests -v`

Expected: all tests pass.

- [ ] **Step 2: Run Python syntax compilation**

Run from the repository root: `python -m compileall -q sales-workbench/app sales-workbench/tests`

Expected: exit code 0.

- [ ] **Step 3: Run the local self-check**

Start the app, request `/`, submit one fake-provider query, poll it to success and request its company detail page.

Expected: HTTP 200 for the home and detail pages; job reaches `succeeded`.

- [ ] **Step 4: Inspect the rendered UI**

Verify the home and company pages at desktop width for text fit, focus visibility, status updates and candidate selection. Fix only observed defects.

- [ ] **Step 5: Verify secret and runtime exclusions**

Run: `git grep -n -E "password|passwd|cookie|storageState" -- sales-workbench` and inspect each match for documentation or code that does not contain a real value.

Run: `git status --short && git ls-files sales-workbench/data`

Expected: no credentials and no tracked runtime files.

- [ ] **Step 6: Commit verification fixes if any**

```bash
git add sales-workbench
git commit -m "fix: address MVP verification findings"
```

Skip this commit when verification produces no source changes.
