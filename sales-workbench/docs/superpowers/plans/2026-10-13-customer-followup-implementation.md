# Customer Follow-up Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add locally persisted purchase status, structured purchase items, and multiple customer contacts to every company record.

**Architecture:** Extend the existing SQLite layer with additive migrations and focused CRUD functions. Add ordinary Flask form routes and server-rendered sections to the existing company detail page; source refreshes continue to update only scraped company fields.

**Tech Stack:** Python 3.9, Flask 2.2, SQLite, Jinja, unittest, existing CSS.

**Spec:** `docs/superpowers/specs/2026-10-13-customer-followup-and-ai-recommendations-design.md`

## Global Constraints

- Purchase status is exactly `未采购` or `已采购`; default is `未采购`.
- A company may have multiple purchase items and multiple contacts.
- Source refreshes must not overwrite manually entered sales data.
- Existing databases must be upgraded in place without dropping or rebuilding tables.
- No new front-end framework or runtime dependency.
- Customer data remains local and excluded from Git.

---

### Task 1: Freeze the Tested 0.1.3 Baseline

**Files:**
- Modify: `README.md`
- Verify: `app/provider.py`
- Verify: `tests/test_provider.py`
- Verify: `packaging/CompanyLookupMVP.iss`
- Verify: `packaging/build-installer.ps1`

**Interfaces:**
- Consumes: current working tree containing the tested Edge and installer fixes.
- Produces: a clean baseline commit before schema work begins.

- [ ] **Step 1: Correct stale browser and installer copy in README**

Change “Chrome” to “Microsoft Edge” and make the installer example version-neutral:

```markdown
3. 在打开的 Microsoft Edge 中手动完成登录或验证。

双击最新的 `企业客户查询工作台-Setup-<版本号>.exe` 覆盖安装。
```

- [ ] **Step 2: Run the baseline verification**

Run:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
node --check app\static\app.js
git diff --check
```

Expected: 53 tests pass, JavaScript syntax check exits 0, and `git diff --check` reports no errors.

- [ ] **Step 3: Commit the tested baseline**

```powershell
git add .gitignore README.md app packaging run_workbench.py tests
git commit -m "fix: stabilize Edge-backed Windows lookup"
```

### Task 2: Add Sales Data Migrations and CRUD

**Files:**
- Modify: `app/db.py`
- Modify: `tests/test_db.py`

**Interfaces:**
- Consumes: `get_db()`, `init_db()`, `get_company(company_id)`, and `_now()`.
- Produces: `set_purchase_status(company_id, status)`, `list_purchase_items(company_id)`, `add_purchase_item(company_id, item)`, `delete_purchase_item(company_id, item_id)`, `list_company_contacts(company_id)`, `add_company_contact(company_id, contact)`, and `delete_company_contact(company_id, contact_id)`.

- [ ] **Step 1: Write failing migration and CRUD tests**

Add tests that create an old `companies` table without the new column, call `init_db()`, and verify the default. Add one round-trip test:

```python
def test_sales_records_round_trip(self):
    company_id = upsert_company({"name": "采购示例公司"})
    set_purchase_status(company_id, "已采购")
    item_id = add_purchase_item(company_id, {
        "item_name": "三相电能表",
        "model": "ADL400",
        "quantity": "2",
        "amount": "1680.00",
        "purchased_at": "2026-10-13",
    })
    contact_id = add_company_contact(company_id, {
        "name": "张经理",
        "contact": "手机或微信",
        "needs": "厂区能耗分项计量",
    })

    self.assertEqual(get_company(company_id)["purchase_status"], "已采购")
    self.assertEqual(list_purchase_items(company_id)[0]["id"], item_id)
    self.assertEqual(list_company_contacts(company_id)[0]["id"], contact_id)
```

Also assert `set_purchase_status(company_id, "跟进中")` raises `ValueError`, and deleting an item/contact through another company id returns `False`.

- [ ] **Step 2: Run the database tests to verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_db -v
```

Expected: import or assertion failures because the schema and CRUD functions do not exist.

- [ ] **Step 3: Implement additive schema migration**

After the existing `CREATE TABLE` script, inspect columns and add the company field only when absent:

```python
columns = {row["name"] for row in get_db().execute("PRAGMA table_info(companies)")}
if "purchase_status" not in columns:
    get_db().execute(
        "ALTER TABLE companies ADD COLUMN purchase_status TEXT NOT NULL DEFAULT '未采购'"
    )
```

Create `purchase_items` and `company_contacts` with foreign keys to `companies(id)` and timestamps. Do not add `purchase_status` to `COMPANY_FIELDS`; that keeps scraper refreshes from touching it.

- [ ] **Step 4: Implement minimal CRUD functions**

Use parameterized SQL and explicit company ownership on delete:

```python
PURCHASE_STATUSES = {"未采购", "已采购"}

def set_purchase_status(company_id: int, status: str) -> None:
    if status not in PURCHASE_STATUSES:
        raise ValueError("采购状态无效")
    cursor = get_db().execute(
        "UPDATE companies SET purchase_status = ?, updated_at = ? WHERE id = ?",
        (status, _now(), company_id),
    )
    if cursor.rowcount != 1:
        raise ValueError("企业不存在")
    get_db().commit()

def delete_purchase_item(company_id: int, item_id: int) -> bool:
    cursor = get_db().execute(
        "DELETE FROM purchase_items WHERE id = ? AND company_id = ?",
        (item_id, company_id),
    )
    get_db().commit()
    return cursor.rowcount == 1
```

Store quantity and amount as text in this MVP so users can enter units and negotiated values without lossy numeric coercion.

- [ ] **Step 5: Run database tests to verify GREEN**

Run:

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_db -v
```

Expected: all database tests pass.

- [ ] **Step 6: Commit database support**

```powershell
git add app/db.py tests/test_db.py
git commit -m "feat: store purchase records and customer contacts"
```

### Task 3: Add Validated Flask Form Routes

**Files:**
- Modify: `app/web.py`
- Modify: `tests/test_web.py`

**Interfaces:**
- Consumes: CRUD functions from Task 2.
- Produces: POST routes for status, purchase items, and contacts; enhanced `company_detail()` context.

- [ ] **Step 1: Write failing route tests**

Add tests that post valid form data and follow redirects:

```python
response = self.client.post(
    f"/companies/{company_id}/purchase-items",
    data={
        "item_name": "导轨式电能表",
        "model": "ADL400",
        "quantity": "3",
        "amount": "2500",
        "purchased_at": "2026-10-13",
    },
    follow_redirects=True,
)
self.assertEqual(response.status_code, 200)
self.assertIn("ADL400", response.get_data(as_text=True))
```

Cover status change, contact creation, blank required names returning 400, and deletion that includes both company id and record id.

- [ ] **Step 2: Run web tests to verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_web -v
```

Expected: 404 responses for the new routes.

- [ ] **Step 3: Implement routes and detail context**

Use Post/Redirect/Get for successful writes:

```python
@bp.post("/companies/<int:company_id>/purchase-status")
def update_purchase_status(company_id):
    company = get_company(company_id)
    if company is None:
        abort(404)
    try:
        set_purchase_status(company_id, request.form.get("purchase_status", ""))
    except ValueError as error:
        return str(error), 400
    return redirect(url_for("web.company_detail", company_id=company_id))
```

Trim every form value. Require `item_name` for purchase items and `name` for contacts. Delete routes return 404 when the record does not belong to the company.

Pass both lists to the template:

```python
return render_template(
    "company.html",
    company=company,
    purchase_items=list_purchase_items(company_id),
    contacts=list_company_contacts(company_id),
)
```

- [ ] **Step 4: Run web tests to verify GREEN**

Run:

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_web -v
```

Expected: all web tests pass.

- [ ] **Step 5: Commit routes**

```powershell
git add app/web.py tests/test_web.py
git commit -m "feat: add customer follow-up routes"
```

### Task 4: Render Purchase and Contact Management

**Files:**
- Modify: `app/templates/company.html`
- Modify: `app/templates/index.html`
- Modify: `app/static/app.css`
- Modify: `tests/test_web.py`

**Interfaces:**
- Consumes: `company.purchase_status`, `purchase_items`, `contacts`, and Task 3 routes.
- Produces: accessible server-rendered forms and status badges.

- [ ] **Step 1: Write failing rendering assertions**

Extend the detail test:

```python
self.assertIn("采购状态", html)
self.assertIn("采购明细", html)
self.assertIn("对接联系人", html)
self.assertIn('name="item_name"', html)
self.assertIn('name="contact"', html)
```

Extend the index test to assert `未采购` is visible for a new company.

- [ ] **Step 2: Run rendering tests to verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_web -v
```

Expected: missing copy and form fields.

- [ ] **Step 3: Add compact sections and forms**

Add a two-option select and submit button:

```html
<form method="post" action="{{ url_for('web.update_purchase_status', company_id=company.id) }}">
  <label for="purchase-status">采购状态</label>
  <select id="purchase-status" name="purchase_status">
    <option value="未采购" {% if company.purchase_status == '未采购' %}selected{% endif %}>未采购</option>
    <option value="已采购" {% if company.purchase_status == '已采购' %}selected{% endif %}>已采购</option>
  </select>
  <button class="primary-button" type="submit">保存状态</button>
</form>
```

Render purchase items and contacts as responsive tables. Each add form uses explicit labels; each delete button includes a confirmation-free POST because it deletes only one visible row. Add CSS classes by extending the existing panel, table, field, and button styles rather than introducing a second design system.

- [ ] **Step 4: Run rendering and full tests**

Run:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
node --check app\static\app.js
git diff --check
```

Expected: all tests pass and syntax checks exit 0.

- [ ] **Step 5: Commit the customer-management UI**

```powershell
git add app/templates/company.html app/templates/index.html app/static/app.css tests/test_web.py
git commit -m "feat: manage purchases and customer contacts"
```

### Task 5: Customer Follow-up Checkpoint

**Files:**
- Modify: `README.md`
- Verify: all files changed in Tasks 1-4.

**Interfaces:**
- Consumes: completed customer follow-up feature.
- Produces: independently usable and documented local customer management before AI work begins.

- [ ] **Step 1: Document local sales records**

Add a short README section stating that purchase and contact data lives in `%LOCALAPPDATA%\CompanyLookupMVP\workbench.db`, survives installer upgrades, and is not sent to the enterprise information source.

- [ ] **Step 2: Run the checkpoint suite**

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B -m compileall -q app run_workbench.py
node --check app\static\app.js
git diff --check
```

Expected: all commands exit 0.

- [ ] **Step 3: Commit checkpoint documentation**

```powershell
git add README.md
git commit -m "docs: explain local customer follow-up data"
```
