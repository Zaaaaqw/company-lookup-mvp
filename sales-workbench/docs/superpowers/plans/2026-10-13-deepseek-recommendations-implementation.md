# DeepSeek Product Recommendations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add per-machine encrypted DeepSeek configuration and background company analysis constrained to a bundled Acrel product catalog.

**Architecture:** A small Windows secret store protects the API key with DPAPI. A catalog loader and DeepSeek client form an isolated AI boundary; a background analysis service writes only validated successful results to SQLite, while Flask routes and the company page provide settings, generation, polling, and rendering.

**Tech Stack:** Python 3.9 standard library, Flask 2.2, SQLite, Jinja, Windows DPAPI through `ctypes`, unittest, DeepSeek Chat Completions API.

**Spec:** `docs/superpowers/specs/2026-10-13-customer-followup-and-ai-recommendations-design.md`

## Global Constraints

- Model is `deepseek-flash` at `https://api.deepseek.com`.
- Each Windows computer supplies its own API key; no key enters Git, SQLite, logs, exceptions, or the installer.
- Only company name, industry, business scope, company size, and bundled product data are sent to DeepSeek.
- Contacts, contact details, needs, purchase status, purchase items, and amounts are never sent.
- Recommendations are filtered against bundled official-product names and limited to five.
- Failed generation preserves the last successful analysis.
- Runtime tests never call the real DeepSeek API.
- Final installer version is `0.2.0`.

---

### Task 1: Bundle and Validate the Acrel Catalog

**Files:**
- Create: `app/product_catalog.py`
- Create: `app/data/acrel_products.json`
- Create: `tests/test_product_catalog.py`
- Modify: `packaging/build-installer.ps1`

**Interfaces:**
- Consumes: bundled JSON at `app/data/acrel_products.json`.
- Produces: `load_product_catalog() -> list[dict]` and `catalog_by_name() -> dict[str, dict]`.

- [ ] **Step 1: Write failing catalog tests**

```python
def test_catalog_contains_required_fields_and_unique_names(self):
    products = load_product_catalog()
    self.assertGreaterEqual(len(products), 20)
    self.assertEqual(len(products), len({item["name"] for item in products}))
    for item in products:
        self.assertEqual(
            set(item), {"name", "category", "summary", "scenarios", "source_url"}
        )
        self.assertTrue(item["source_url"].startswith("https://www.acrel.cn/"))
```

Also assert the catalog includes at least one entry from each required category: power monitoring, energy metering, power quality, electrical safety, energy efficiency, new energy, and smart lighting.

- [ ] **Step 2: Run the test to verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_product_catalog -v
```

Expected: import failure because the loader does not exist.

- [ ] **Step 3: Create the catalog snapshot and loader**

The JSON must contain official names such as `APView电能质量在线监测`, `ADL400三相导轨式电能表`, `ADW300三相物联网电能表`, `AAFD-40故障电弧探测器`, `ARCM300T智慧用电在线监控装置`, `AM5SE新能源保护测控装置`, `AIM-D100-TS储能直流绝缘监测仪`, `ASL120 KNX智能照明`, `AEV汽车充电桩`, and `Acrel-5000建筑能耗分析管理系统`, each with the matching official source URL.

Load relative to the package module:

```python
CATALOG_PATH = Path(__file__).with_name("data") / "acrel_products.json"

def load_product_catalog() -> list:
    products = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    required = {"name", "category", "summary", "scenarios", "source_url"}
    if not isinstance(products, list) or any(set(item) != required for item in products):
        raise ValueError("安科瑞产品知识库格式无效")
    return products
```

Add `--add-data "$root\app\data;app\data"` to the PyInstaller command.

- [ ] **Step 4: Run catalog tests to verify GREEN**

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_product_catalog -v
```

Expected: all catalog tests pass.

- [ ] **Step 5: Commit catalog support**

```powershell
git add app/data/acrel_products.json app/product_catalog.py tests/test_product_catalog.py packaging/build-installer.ps1
git commit -m "feat: bundle Acrel product catalog"
```

### Task 2: Store the DeepSeek Key with Windows DPAPI

**Files:**
- Create: `app/secrets.py`
- Create: `tests/test_secrets.py`
- Modify: `app/web.py`
- Create: `app/templates/settings.html`
- Modify: `app/templates/index.html`
- Modify: `tests/test_web.py`

**Interfaces:**
- Consumes: application `DATA_DIR`.
- Produces: `save_api_key(data_dir, api_key)`, `load_api_key(data_dir)`, `delete_api_key(data_dir)`, and `/settings` routes.

- [ ] **Step 1: Write failing secret-store tests**

Patch only the OS encryption boundary:

```python
@patch("app.secrets._protect", return_value=b"encrypted")
@patch("app.secrets._unprotect", return_value=b"sk-test")
def test_api_key_round_trip(self, unprotect, protect):
    save_api_key(self.root, " sk-test ")
    self.assertEqual(load_api_key(self.root), "sk-test")
    self.assertNotIn(b"sk-test", (self.root / "deepseek.key").read_bytes())
```

Also test blank keys are rejected and delete removes the encrypted file.

- [ ] **Step 2: Run secret tests to verify RED**

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_secrets -v
```

Expected: import failure.

- [ ] **Step 3: Implement DPAPI storage**

Use `CryptProtectData` and `CryptUnprotectData` through `ctypes.windll.crypt32`, with `CRYPTPROTECT_UI_FORBIDDEN`. Store only encrypted bytes in `deepseek.key`; never include the key in an exception message.

```python
def save_api_key(data_dir: Path, api_key: str) -> None:
    api_key = api_key.strip()
    if not api_key:
        raise ValueError("请输入 DeepSeek API Key")
    path = Path(data_dir) / "deepseek.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_protect(api_key.encode("utf-8")))
```

- [ ] **Step 4: Add settings routes and page**

Implement `GET /settings`, `POST /settings/api-key`, and `POST /settings/api-key/delete`. The page displays only `已配置` or `未配置`; it never renders the stored value. Add an “AI 设置” link to the index header.

- [ ] **Step 5: Run secret and web tests to verify GREEN**

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_secrets tests.test_web -v
```

Expected: all tests pass.

- [ ] **Step 6: Commit encrypted settings**

```powershell
git add app/secrets.py app/web.py app/templates/settings.html app/templates/index.html tests/test_secrets.py tests/test_web.py
git commit -m "feat: add encrypted DeepSeek settings"
```

### Task 3: Implement the DeepSeek Analysis Boundary

**Files:**
- Create: `app/ai_client.py`
- Create: `tests/test_ai_client.py`
- Modify: `app/web.py`
- Modify: `app/templates/settings.html`
- Modify: `tests/test_web.py`

**Interfaces:**
- Consumes: `analyze_company(api_key: str, company: dict, catalog: list[dict])` inputs.
- Produces: validated analysis dict with `business_summary`, `potential_needs`, `recommendations`, `sales_questions`, and `disclaimer`.

- [ ] **Step 1: Write failing privacy, request, and parser tests**

```python
def test_prompt_excludes_manual_sales_data(self):
    company = {
        "name": "示例制造公司",
        "industry": "制造业",
        "business_scope": "生产电气设备",
        "company_size": "100-499人",
        "purchase_status": "已采购",
        "contacts": [{"name": "张经理", "contact": "secret"}],
    }
    payload = build_request(company, self.catalog)
    serialized = json.dumps(payload, ensure_ascii=False)
    self.assertIn("生产电气设备", serialized)
    self.assertNotIn("张经理", serialized)
    self.assertNotIn("secret", serialized)
    self.assertNotIn("已采购", serialized)
```

Mock `urlopen` and verify the Authorization header is `Bearer <key>`, model is `deepseek-flash`, JSON response format is requested, unknown products are removed, and at most five recommendations remain.

- [ ] **Step 2: Run AI client tests to verify RED**

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_ai_client -v
```

Expected: import failure.

- [ ] **Step 3: Implement request construction and HTTP call**

Use `urllib.request.Request` with a 60-second timeout and fixed endpoint `https://api.deepseek.com/chat/completions`. The system prompt must state that recommendations may only use names from the provided catalog and must return the specified JSON object.

```python
ALLOWED_COMPANY_FIELDS = ("name", "industry", "business_scope", "company_size")

def build_request(company: dict, catalog: list) -> dict:
    safe_company = {key: company.get(key, "") for key in ALLOWED_COMPANY_FIELDS}
    return {
        "model": "deepseek-flash",
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps({"company": safe_company, "catalog": catalog}, ensure_ascii=False)},
        ],
    }
```

Map HTTP 401/403 to `AIClientError("DeepSeek API Key 无效")`, 429 to `AIClientError("DeepSeek 请求过于频繁，请稍后重试")`, and all other network failures to a message that contains no key or response headers.

- [ ] **Step 4: Validate and filter the result**

Require string/list types for all top-level fields. Build a name-to-product map from the catalog; keep only matching names, copy the official `category` and `source_url` from the local catalog, and slice to five.

- [ ] **Step 5: Add the settings connection test**

Add `test_connection(api_key: str) -> None`, using the same fixed endpoint and model with a minimal JSON request. Add `POST /settings/api-key/test`; it loads the saved key, returns a clear 400 response when absent or invalid, and redirects to settings with a success indicator when the client succeeds. Test the route with an injected fake connection checker so web tests remain offline.

```python
@bp.post("/settings/api-key/test")
def test_api_key():
    api_key = load_api_key(Path(current_app.config["DATA_DIR"]))
    if not api_key:
        return "请先保存 DeepSeek API Key", 400
    checker = current_app.config.get("AI_CONNECTION_CHECKER", test_connection)
    try:
        checker(api_key)
    except AIClientError as error:
        return str(error), 400
    return redirect(url_for("web.settings", tested="1"))
```

- [ ] **Step 6: Run AI client and settings tests to verify GREEN**

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_ai_client tests.test_web -v
```

Expected: all tests pass without network access.

- [ ] **Step 7: Commit the AI boundary**

```powershell
git add app/ai_client.py app/web.py app/templates/settings.html tests/test_ai_client.py tests/test_web.py
git commit -m "feat: add validated DeepSeek company analysis"
```

### Task 4: Persist Successful Analyses and Background Runs

**Files:**
- Modify: `app/db.py`
- Create: `app/ai_service.py`
- Modify: `app/__init__.py`
- Modify: `app/web.py`
- Create: `tests/test_ai_service.py`
- Modify: `tests/test_db.py`
- Modify: `tests/test_web.py`

**Interfaces:**
- Consumes: `load_api_key`, `load_product_catalog`, and `analyze_company`.
- Produces: `save_ai_analysis`, `get_ai_analysis`, `create_ai_run`, `get_ai_run`, `update_ai_run`, and `AIAnalysisService.enqueue(company_id) -> int`.

- [ ] **Step 1: Write failing persistence and service tests**

Verify a successful fake client saves the result and marks the run `succeeded`. Verify a failing fake client marks only the run `failed` and leaves an existing analysis unchanged.

```python
self.service.enqueue(company_id)
self.service.wait_until_idle(timeout=2)
self.assertEqual(get_ai_run(1)["status"], "succeeded")
self.assertEqual(get_ai_analysis(company_id)["result"]["business_summary"], "示例摘要")
```

- [ ] **Step 2: Run tests to verify RED**

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_db tests.test_ai_service tests.test_web -v
```

Expected: missing tables, functions, and service.

- [ ] **Step 3: Add additive AI tables and DB functions**

Create `company_ai_analyses` with unique `company_id`, `model`, `result_json`, and `generated_at`. Create `ai_analysis_runs` with `company_id`, `status`, `error_message`, `created_at`, and `updated_at`. JSON decode only after reading rows.

- [ ] **Step 4: Implement the single-worker service**

Follow `QueryService`'s queue/thread pattern. Resolve the key inside the worker, run the client, save analysis only after validation succeeds, then update run status. `wait_until_idle(timeout)` exists only as a deterministic public test helper backed by `queue.join()` polling; production routes use run polling.

- [ ] **Step 5: Register service and API routes**

Create the service in `create_app()` when not testing, register shutdown with `atexit`, and allow test injection through `AI_ANALYSIS_SERVICE`. Add:

```text
POST /api/companies/<company_id>/ai-analysis
GET  /api/ai-analysis-runs/<run_id>
```

The GET response contains only `id`, `company_id`, `status`, and `error_message`.

- [ ] **Step 6: Run service and route tests to verify GREEN**

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_db tests.test_ai_service tests.test_web -v
```

Expected: all tests pass.

- [ ] **Step 7: Commit background analysis**

```powershell
git add app/db.py app/ai_service.py app/__init__.py app/web.py tests/test_db.py tests/test_ai_service.py tests/test_web.py
git commit -m "feat: run and persist AI company analysis"
```

### Task 5: Render and Poll AI Recommendations

**Files:**
- Modify: `app/templates/company.html`
- Create: `app/static/company.js`
- Modify: `app/static/app.css`
- Modify: `app/web.py`
- Modify: `tests/test_web.py`

**Interfaces:**
- Consumes: latest stored analysis and AI run API from Task 4.
- Produces: generation button, progress/error states, recommendation cards, and sales questions.

- [ ] **Step 1: Write failing page assertions**

```python
self.assertIn("AI 企业理解与产品推荐", html)
self.assertIn("生成 AI 分析", html)
self.assertIn("潜在需求", html)
self.assertIn("销售建议问题", html)
```

Seed `save_ai_analysis()` and assert its summary, official product name, reason, and source link render.

- [ ] **Step 2: Run web tests to verify RED**

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_web -v
```

Expected: AI section copy is absent.

- [ ] **Step 3: Pass analysis into the detail template and render it**

Add `analysis=get_ai_analysis(company_id)` to `company_detail()`. Render empty-state guidance when no result exists. For each recommendation, show product name, category, reason, scenario, and an official source link with `target="_blank" rel="noreferrer"`.

- [ ] **Step 4: Add minimal polling JavaScript**

`company.js` posts to the generation endpoint, polls once per second, reloads on `succeeded`, and renders the public error message on `failed`:

```javascript
async function pollRun(runId) {
  const response = await fetch(`/api/ai-analysis-runs/${runId}`);
  const run = await response.json();
  if (run.status === "succeeded") location.reload();
  else if (run.status === "failed") showError(run.error_message);
  else setTimeout(() => pollRun(runId), 1000);
}
```

- [ ] **Step 5: Run web, JavaScript, and full tests**

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
node --check app\static\app.js
node --check app\static\company.js
git diff --check
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit AI presentation**

```powershell
git add app/templates/company.html app/static/company.js app/static/app.css app/web.py tests/test_web.py
git commit -m "feat: show DeepSeek product recommendations"
```

### Task 6: Package, Verify, and Publish 0.2.0

**Files:**
- Modify: `README.md`
- Modify: `packaging/CompanyLookupMVP.iss`
- Modify: `packaging/build-installer.ps1`
- Modify: `tests/test_packaging.py`

**Interfaces:**
- Consumes: complete customer follow-up and AI recommendation features.
- Produces: verified `release/企业客户查询工作台-Setup-0.2.0.exe`, Git commits, pushed branch, and pull request.

- [ ] **Step 1: Write the failing packaging version test**

```python
def test_installer_version_is_020(self):
    iss = (ROOT / "packaging" / "CompanyLookupMVP.iss").read_text(encoding="utf-8")
    script = (ROOT / "packaging" / "build-installer.ps1").read_text(encoding="utf-8")
    self.assertIn('#define AppVersion "0.2.0"', iss)
    self.assertIn("Setup-0.2.0.exe", script)
```

- [ ] **Step 2: Run packaging test to verify RED**

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_packaging -v
```

Expected: version assertion fails while files still reference 0.1.3.

- [ ] **Step 3: Update version and documentation**

Set Inno Setup `AppVersion` to `0.2.0`, output filename to `企业客户查询工作台-Setup-0.2.0`, and update the build script check. README documents customer records, DeepSeek settings, what data is sent, per-machine billing, and that the key is DPAPI-encrypted.

- [ ] **Step 4: Run complete verification**

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B -m compileall -q app run_workbench.py
node --check app\static\app.js
node --check app\static\company.js
git diff --check
```

Expected: all commands exit 0 and no live DeepSeek request occurs.

- [ ] **Step 5: Build the installer**

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File packaging\build-installer.ps1
```

Expected: `release/企业客户查询工作台-Setup-0.2.0.exe` exists.

- [ ] **Step 6: Run clean install and startup smoke test**

Silently install into a verified temporary directory under `packaging`, launch with a temporary `LOCALAPPDATA`, require HTTP 200 from `http://127.0.0.1:5123/`, confirm the settings and company-detail pages load, then silently uninstall. Confirm the temporary SQLite database remains after uninstall.

- [ ] **Step 7: Commit the release**

```powershell
git add README.md packaging/CompanyLookupMVP.iss packaging/build-installer.ps1 tests/test_packaging.py
git commit -m "release: prepare company workbench 0.2.0"
```

- [ ] **Step 8: Verify secrets and publish**

```powershell
git grep -n -E "sk-[A-Za-z0-9_-]{8,}|Authorization: Bearer" -- . ":(exclude)docs/superpowers/plans/*"
git status --short
git push -u origin codex/company-lookup-mvp
gh pr create --base main --head codex/company-lookup-mvp --title "Add customer follow-up and AI product recommendations" --body "Adds purchase tracking, multiple contacts, DPAPI-protected DeepSeek settings, and Acrel-catalog-constrained product recommendations."
```

Expected: grep finds no literal key, working tree is clean, push succeeds, and GitHub returns a pull-request URL.
