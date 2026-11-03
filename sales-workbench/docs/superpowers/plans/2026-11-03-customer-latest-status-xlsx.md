# 客户最新状态 XLSX 导出 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在客户列表导出每家公司一行、仅含最新沟通的格式化 XLSX，并补齐项目名称、客户性质和联系人职位字段。

**Architecture:** SQLite 迁移保存新增业务字段，`app/db.py` 提供当前筛选结果的最新状态行，新的 `app/exporter.py` 只负责把行写成 XLSX。Flask GET 路由返回内存中的工作簿，客户列表沿用现有搜索和阶段参数。

**Tech Stack:** Python 3.9、Flask、SQLite、openpyxl、Jinja2、unittest、PyInstaller、Inno Setup

**Spec:** `docs/superpowers/specs/2026-11-03-customer-latest-status-xlsx-design.md`

## Global Constraints

- 每家公司只导出一行，只取最新一次沟通。
- 导出列顺序固定为：公司名称、项目名称、性质、状态、最新沟通内容、职位、电话、日期。
- 导出当前搜索和阶段筛选的全部结果，不受分页限制。
- 日期按北京时间业务规则显示为 `YYYY-MM-DD`；回访和沟通编辑仍保留时分。
- 旧数据库自动迁移并保留原数据；版本号更新为 0.5.0。
- XLSX 中人工输入只按文本写入，电话保留前导零。

## Review Focus

- 公司没有沟通记录：仍导出一行，沟通/职位/电话为空，日期回退到查询日期。
- 最新沟通没有联系人或联系人已删除：保留沟通内容和日期，职位/电话为空。
- 公司名称、项目或沟通以 `= + - @` 开头：Excel 打开后保持文本，不执行公式。
- 搜索词含 `%` 或 `_` 且同时筛选阶段：导出与客户列表匹配相同公司。
- 空数据集：下载成功，工作簿可打开且只含固定表头。

---

### Task 1: 业务字段迁移与编辑

**Files:**
- Modify: `app/db.py`
- Modify: `app/web.py`
- Modify: `app/templates/company.html`
- Test: `tests/test_db.py`
- Test: `tests/test_web.py`

**Interfaces:**
- Produces: `update_company_sales_profile(company_id: int, project_name: str, customer_nature: str) -> None`
- Produces: `company_contacts.position`; existing `company_contacts.contact` remains the optional phone value.

- [ ] **Step 1: Write failing database migration and round-trip tests**

Add tests asserting old databases gain `companies.project_name`, `companies.customer_nature`, and `company_contacts.position` with empty defaults; repeated `init_db()` preserves prior data; profile and contact fields round-trip.

- [ ] **Step 2: Run the new database tests and verify missing columns/functions fail**

Run: `packaging\.buildvenv\Scripts\python.exe -B -m unittest tests.test_db.DatabaseTest.test_export_fields_migrate_and_round_trip -v`

- [ ] **Step 3: Implement the minimal migrations and profile update function**

Validate `customer_nature` against `{"", "甲方", "总包"}`; trim text at the route boundary; include `position` in contact creation while preserving `contact`.

- [ ] **Step 4: Write and run failing/passing web tests for the profile form and optional phone**

Assert valid updates redirect to the detail page, invalid nature returns 400 without mutation, position renders, phone may be blank, and every POST form includes CSRF.

- [ ] **Step 5: Add the detail forms and labels**

Add a company sales-profile form near customer follow-up; add 职位 and rename 联系方式 to 电话（选填） in the contact table/form.

- [ ] **Step 6: Run affected tests**

Run: `packaging\.buildvenv\Scripts\python.exe -B -m unittest tests.test_db tests.test_web tests.test_sales -v`

- [ ] **Step 7: Commit**

```bash
git add app/db.py app/web.py app/templates/company.html tests/test_db.py tests/test_web.py
git commit -m "feat: add customer export fields"
```

### Task 2: 最新状态查询与 XLSX 构建

**Files:**
- Create: `app/exporter.py`
- Modify: `app/db.py`
- Modify: `requirements.txt`
- Test: `tests/test_exporter.py`

**Interfaces:**
- Consumes: existing `_company_filter(search: str, stage: str)` matching list semantics.
- Produces: `list_latest_status_export(search: str = "", stage: str = "") -> list[dict]`.
- Produces: `build_latest_status_workbook(rows: list[dict]) -> bytes`.
- Produces: `export_filename(day: date) -> str`.

- [ ] **Step 1: Write failing tests for row selection**

Cover one row per company, latest `occurred_at` then highest ID tie-break, current contact position/phone, deleted or absent contact, no communication fallback date, status mapping, wildcard-safe combined filters, and no pagination limit.

- [ ] **Step 2: Run row-selection tests and verify the interface is missing**

Run: `packaging\.buildvenv\Scripts\python.exe -B -m unittest tests.test_exporter.ExportQueryTest -v`

- [ ] **Step 3: Implement `list_latest_status_export` in `app/db.py`**

Use one SQL query with a correlated latest-communication ID and a left join to the current contact; return display-ready dictionaries in the fixed column semantics.

- [ ] **Step 4: Write failing workbook tests with `openpyxl.load_workbook`**

Assert sheet name, exact headers/order, values, date strings, text phone format, formula-prefix neutralization, freeze pane, auto-filter, wrap, widths, and header-only empty workbook.

- [ ] **Step 5: Add pinned `openpyxl` dependency and implement `app/exporter.py`**

Build the workbook in `BytesIO`; apply only the approved header, widths, filter, freeze and wrap formatting. Prefix text beginning with `= + - @` using an Excel text apostrophe.

- [ ] **Step 6: Run exporter tests**

Run: `packaging\.buildvenv\Scripts\python.exe -B -m unittest tests.test_exporter -v`

- [ ] **Step 7: Commit**

```bash
git add requirements.txt app/db.py app/exporter.py tests/test_exporter.py
git commit -m "feat: build latest customer status workbook"
```

### Task 3: 下载路由、列表入口和日期简化

**Files:**
- Modify: `app/web.py`
- Modify: `app/templates/companies.html`
- Modify: `app/templates/index.html`
- Modify: `app/templates/company.html`
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: `list_latest_status_export(search, stage)` and `build_latest_status_workbook(rows)` from Task 2.
- Produces: GET `/companies/export.xlsx?q=<search>&stage=<stage>` with XLSX content and UTF-8 attachment filename.

- [ ] **Step 1: Write failing route tests**

Assert MIME type, ZIP/XLSX signature, UTF-8 filename, current filters, fixed workbook contents, invalid stage 400, and host protection.

- [ ] **Step 2: Run route tests and verify 404/failures**

Run: `packaging\.buildvenv\Scripts\python.exe -B -m unittest tests.test_web.WebTest.test_export_latest_customer_status_xlsx -v`

- [ ] **Step 3: Implement the export route and list button**

Reuse the list route's trimmed `q` and validated `stage`; preserve both parameters in the export link. Return `send_file(BytesIO(...), as_attachment=True, download_name=...)`.

- [ ] **Step 4: Add failing date-display tests, then shorten only query timestamps**

Assert index, company list and detail show `YYYY-MM-DD` without `T...`; task due times and communication times still show hours and minutes.

- [ ] **Step 5: Run web and sales tests**

Run: `packaging\.buildvenv\Scripts\python.exe -B -m unittest tests.test_web tests.test_sales -v`

- [ ] **Step 6: Commit**

```bash
git add app/web.py app/templates/companies.html app/templates/index.html app/templates/company.html tests/test_web.py
git commit -m "feat: export filtered customer status"
```

### Task 4: 0.5.0 发布与端到端验证

**Files:**
- Modify: `README.md`
- Modify: `packaging/CompanyLookupMVP.iss`
- Modify: `packaging/build-installer.ps1`
- Modify: `tests/test_packaging.py`

**Interfaces:**
- Consumes: all prior tasks.
- Produces: `release/企业客户查询工作台-Setup-0.5.0.exe`.

- [ ] **Step 1: Write the failing 0.5.0 packaging assertion**

Update packaging tests to require AppVersion, output filename and build script path `0.5.0`.

- [ ] **Step 2: Update release metadata and README**

Document new fields, export behavior, date rule, backup guidance and one-row/latest-communication semantics.

- [ ] **Step 3: Install dependencies into the build environment and run full verification**

Run:

```powershell
packaging\.buildvenv\Scripts\python.exe -m pip install -r requirements.txt
packaging\.buildvenv\Scripts\python.exe -B -m unittest discover -s tests -v
node --check app\static\app.js
node --check app\static\company.js
git diff --check
```

- [ ] **Step 4: Real-browser acceptance**

With synthetic data, edit project/nature/position/optional phone, confirm query dates are short, export filtered XLSX, reopen it and compare the single latest row with the page.

- [ ] **Step 5: Build and smoke-test the installer**

Build 0.5.0, install to a verified project-local temporary directory, launch with isolated `LOCALAPPDATA`, verify `/`, `/companies`, the export route and database migration, then stop the exact process and clean only the verified temporary paths.

- [ ] **Step 6: Commit and push the existing branch/PR**

```bash
git add README.md packaging/CompanyLookupMVP.iss packaging/build-installer.ps1 tests/test_packaging.py
git commit -m "release: prepare company workbench 0.5.0"
git push origin codex/company-lookup-mvp
```

