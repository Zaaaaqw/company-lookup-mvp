import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from flask import current_app, g


COMPANY_FIELDS = (
    "credit_code",
    "name",
    "former_names",
    "status",
    "legal_representative",
    "registered_capital",
    "established_at",
    "industry",
    "company_size",
    "address",
    "business_scope",
    "phone",
    "email",
    "website",
    "risk_summary",
    "source_url",
    "extra_data",
    "queried_at",
)
COMPANY_JSON_FIELDS = {"former_names", "risk_summary", "extra_data"}
QUERY_JSON_FIELDS = {"candidates", "selected_candidate"}
QUERY_UPDATE_FIELDS = {
    "status",
    "candidates",
    "selected_candidate",
    "company_id",
    "error_code",
    "error_message",
    "diagnostic_path",
}
AI_RUN_UPDATE_FIELDS = {"status", "error_message"}
PURCHASE_STATUSES = {"未采购", "已采购"}
CUSTOMER_NATURES = {"", "甲方", "总包"}
BEIJING = timezone(timedelta(hours=8))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _beijing_date(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return (value or "")[:10]
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(BEIJING)
    return parsed.date().isoformat()


def _normalize_name(name: str) -> str:
    return "".join(name.strip().replace("（", "(").replace("）", ")").split())


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        database = Path(current_app.config["DATABASE"])
        database.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(str(database))
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_error=None) -> None:
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init_db() -> None:
    get_db().executescript(
        """
        CREATE TABLE IF NOT EXISTS companies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            credit_code TEXT UNIQUE,
            normalized_name TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            former_names TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT '',
            legal_representative TEXT NOT NULL DEFAULT '',
            registered_capital TEXT NOT NULL DEFAULT '',
            established_at TEXT NOT NULL DEFAULT '',
            industry TEXT NOT NULL DEFAULT '',
            company_size TEXT NOT NULL DEFAULT '',
            address TEXT NOT NULL DEFAULT '',
            business_scope TEXT NOT NULL DEFAULT '',
            phone TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL DEFAULT '',
            website TEXT NOT NULL DEFAULT '',
            risk_summary TEXT NOT NULL DEFAULT '{}',
            source_url TEXT NOT NULL DEFAULT '',
            extra_data TEXT NOT NULL DEFAULT '{}',
            queried_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS query_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            query TEXT NOT NULL,
            status TEXT NOT NULL,
            candidates TEXT NOT NULL DEFAULT '[]',
            selected_candidate TEXT NOT NULL DEFAULT '{}',
            company_id INTEGER,
            error_code TEXT NOT NULL DEFAULT '',
            error_message TEXT NOT NULL DEFAULT '',
            diagnostic_path TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(company_id) REFERENCES companies(id)
        );

        CREATE TABLE IF NOT EXISTS purchase_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL,
            item_name TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            quantity TEXT NOT NULL DEFAULT '',
            amount TEXT NOT NULL DEFAULT '',
            purchased_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(company_id) REFERENCES companies(id)
        );

        CREATE TABLE IF NOT EXISTS company_contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            contact TEXT NOT NULL DEFAULT '',
            position TEXT NOT NULL DEFAULT '',
            needs TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(company_id) REFERENCES companies(id)
        );

        CREATE TABLE IF NOT EXISTS company_ai_analyses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL UNIQUE,
            model TEXT NOT NULL,
            result_json TEXT NOT NULL,
            generated_at TEXT NOT NULL,
            FOREIGN KEY(company_id) REFERENCES companies(id)
        );

        CREATE TABLE IF NOT EXISTS ai_analysis_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            error_message TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(company_id) REFERENCES companies(id)
        );
        """
    )
    columns = {
        row["name"] for row in get_db().execute("PRAGMA table_info(companies)")
    }
    if "purchase_status" not in columns:
        get_db().execute(
            "ALTER TABLE companies ADD COLUMN purchase_status TEXT NOT NULL DEFAULT '未采购'"
        )
    if "sales_stage" not in columns:
        get_db().execute("ALTER TABLE companies ADD COLUMN sales_stage TEXT NOT NULL DEFAULT '待联系'")
    if "project_name" not in columns:
        get_db().execute("ALTER TABLE companies ADD COLUMN project_name TEXT NOT NULL DEFAULT ''")
    if "customer_nature" not in columns:
        get_db().execute("ALTER TABLE companies ADD COLUMN customer_nature TEXT NOT NULL DEFAULT ''")
    contact_columns = {
        row["name"] for row in get_db().execute("PRAGMA table_info(company_contacts)")
    }
    if "position" not in contact_columns:
        get_db().execute("ALTER TABLE company_contacts ADD COLUMN position TEXT NOT NULL DEFAULT ''")
    get_db().executescript("""
        CREATE TABLE IF NOT EXISTS communication_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL REFERENCES companies(id),
            contact_id INTEGER,
            contact_name TEXT NOT NULL DEFAULT '',
            occurred_at TEXT NOT NULL,
            channel TEXT NOT NULL,
            content TEXT NOT NULL,
            next_action TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS communication_company_time
            ON communication_records(company_id, occurred_at DESC, id DESC);
        CREATE TABLE IF NOT EXISTS followup_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL REFERENCES companies(id),
            contact_id INTEGER,
            contact_name TEXT NOT NULL DEFAULT '',
            due_at TEXT NOT NULL,
            subject TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            completed_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS followup_due ON followup_tasks(status, due_at);
        CREATE INDEX IF NOT EXISTS followup_company ON followup_tasks(company_id, status, due_at);
    """)
    get_db().commit()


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


def update_company_sales_profile(
    company_id: int, project_name: str, customer_nature: str
) -> None:
    if customer_nature not in CUSTOMER_NATURES:
        raise ValueError("客户性质无效")
    cursor = get_db().execute(
        "UPDATE companies SET project_name = ?, customer_nature = ?, updated_at = ? WHERE id = ?",
        (project_name, customer_nature, _now(), company_id),
    )
    if cursor.rowcount != 1:
        raise ValueError("企业不存在")
    get_db().commit()


def list_purchase_items(company_id: int) -> list:
    rows = get_db().execute(
        "SELECT * FROM purchase_items WHERE company_id = ? ORDER BY id", (company_id,)
    ).fetchall()
    return [dict(row) for row in rows]


def add_purchase_item(company_id: int, item: dict) -> int:
    now = _now()
    cursor = get_db().execute(
        """INSERT INTO purchase_items
           (company_id, item_name, model, quantity, amount, purchased_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            company_id,
            item.get("item_name", ""),
            item.get("model", ""),
            item.get("quantity", ""),
            item.get("amount", ""),
            item.get("purchased_at", ""),
            now,
        ),
    )
    get_db().commit()
    return int(cursor.lastrowid)


def delete_purchase_item(company_id: int, item_id: int) -> bool:
    cursor = get_db().execute(
        "DELETE FROM purchase_items WHERE id = ? AND company_id = ?",
        (item_id, company_id),
    )
    get_db().commit()
    return cursor.rowcount == 1


def list_company_contacts(company_id: int) -> list:
    rows = get_db().execute(
        "SELECT * FROM company_contacts WHERE company_id = ? ORDER BY id", (company_id,)
    ).fetchall()
    return [dict(row) for row in rows]


def add_company_contact(company_id: int, contact: dict) -> int:
    now = _now()
    cursor = get_db().execute(
        """INSERT INTO company_contacts
           (company_id, name, contact, position, needs, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            company_id,
            contact.get("name", ""),
            contact.get("contact", ""),
            contact.get("position", ""),
            contact.get("needs", ""),
            now,
            now,
        ),
    )
    get_db().commit()
    return int(cursor.lastrowid)


def delete_company_contact(company_id: int, contact_id: int) -> bool:
    cursor = get_db().execute(
        "DELETE FROM company_contacts WHERE id = ? AND company_id = ?",
        (contact_id, company_id),
    )
    get_db().commit()
    return cursor.rowcount == 1


def _company_from_row(row: Optional[sqlite3.Row]) -> Optional[dict]:
    if row is None:
        return None
    company = dict(row)
    company.pop("normalized_name", None)
    company["queried_date"] = _beijing_date(company["queried_at"])
    for field in COMPANY_JSON_FIELDS:
        company[field] = json.loads(company[field])
    return company


def _query_from_row(row: Optional[sqlite3.Row]) -> Optional[dict]:
    if row is None:
        return None
    query = dict(row)
    for field in QUERY_JSON_FIELDS:
        query[field] = json.loads(query[field])
    return query


def upsert_company(company: dict) -> int:
    name = company["name"].strip()
    normalized_name = _normalize_name(name)
    credit_code = (company.get("credit_code") or "").strip() or None
    connection = get_db()
    existing = None
    if credit_code:
        existing = connection.execute(
            "SELECT * FROM companies WHERE credit_code = ?", (credit_code,)
        ).fetchone()
    if existing is None:
        existing = connection.execute(
            "SELECT * FROM companies WHERE normalized_name = ?", (normalized_name,)
        ).fetchone()

    now = _now()
    values = {}
    for field in COMPANY_FIELDS:
        incoming = company.get(field)
        if field == "queried_at":
            value = incoming or now
        elif incoming:
            value = incoming
        elif existing is not None:
            value = (
                json.loads(existing[field])
                if field in COMPANY_JSON_FIELDS
                else existing[field]
            )
        elif field == "former_names":
            value = []
        elif field in {"risk_summary", "extra_data"}:
            value = {}
        else:
            value = ""
        values[field] = json.dumps(value, ensure_ascii=False) if field in COMPANY_JSON_FIELDS else value
    values["name"] = name
    values["credit_code"] = credit_code

    if existing is None:
        columns = ["normalized_name", *COMPANY_FIELDS, "created_at", "updated_at"]
        params = [normalized_name, *(values[field] for field in COMPANY_FIELDS), now, now]
        placeholders = ", ".join("?" for _ in columns)
        cursor = connection.execute(
            f"INSERT INTO companies ({', '.join(columns)}) VALUES ({placeholders})",
            params,
        )
        company_id = cursor.lastrowid
    else:
        assignments = ["normalized_name = ?"] + [f"{field} = ?" for field in COMPANY_FIELDS]
        params = [normalized_name, *(values[field] for field in COMPANY_FIELDS), now, existing["id"]]
        connection.execute(
            f"UPDATE companies SET {', '.join(assignments)}, updated_at = ? WHERE id = ?",
            params,
        )
        company_id = existing["id"]
    connection.commit()
    return int(company_id)


def get_company(company_id: int) -> Optional[dict]:
    row = get_db().execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
    return _company_from_row(row)


def find_company_by_name(name: str) -> Optional[dict]:
    row = get_db().execute(
        "SELECT * FROM companies WHERE normalized_name = ?", (_normalize_name(name),)
    ).fetchone()
    return _company_from_row(row)


def list_recent_companies(limit: int = 10) -> list:
    rows = get_db().execute(
        "SELECT * FROM companies ORDER BY queried_at DESC, id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [_company_from_row(row) for row in rows]


def _company_name_search_pattern(search: str) -> str:
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _company_filter(search: str, stage: str):
    clauses, parameters = [], []
    if search:
        clauses.append("companies.name LIKE ? ESCAPE '\\'")
        parameters.append(_company_name_search_pattern(search))
    if stage:
        clauses.append("companies.sales_stage = ?")
        parameters.append(stage)
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), parameters


def count_companies(search: str = "", stage: str = "") -> int:
    where, parameters = _company_filter(search, stage)
    row = get_db().execute("SELECT COUNT(*) AS count FROM companies" + where, parameters).fetchone()
    return row["count"]


def list_companies(search: str = "", limit: Optional[int] = None, offset: int = 0, stage: str = "") -> list:
    where, parameters = _company_filter(search, stage)
    query = """SELECT companies.*, (SELECT MIN(due_at) FROM followup_tasks
        WHERE company_id=companies.id AND status='pending') AS next_followup_at FROM companies""" + where
    query += " ORDER BY queried_at DESC, id DESC"
    if limit is not None:
        query += " LIMIT ? OFFSET ?"
        parameters.extend((limit, offset))
    rows = get_db().execute(query, parameters).fetchall()
    return [_company_from_row(row) for row in rows]


def list_latest_status_export(search: str = "", stage: str = "") -> list[dict]:
    where, parameters = _company_filter(search, stage)
    rows = get_db().execute(
        """SELECT companies.name AS company_name,
            companies.project_name,
            companies.customer_nature,
            CASE WHEN companies.purchase_status='已采购' THEN '采购' ELSE '未采购' END
                AS purchase_status,
            COALESCE(latest.content, '') AS communication_content,
            COALESCE(person.position, '') AS position,
            COALESCE(person.contact, '') AS phone,
            COALESCE(latest.occurred_at, companies.queried_at) AS date
        FROM companies
        LEFT JOIN communication_records AS latest ON latest.id = (
            SELECT record.id FROM communication_records AS record
            WHERE record.company_id=companies.id
            ORDER BY record.occurred_at DESC, record.id DESC LIMIT 1
        )
        LEFT JOIN company_contacts AS person
            ON person.id=latest.contact_id AND person.company_id=companies.id
        """
        + where
        + " ORDER BY companies.queried_at DESC, companies.id DESC",
        parameters,
    ).fetchall()
    result = [dict(row) for row in rows]
    for row in result:
        row["date"] = _beijing_date(row["date"])
    return result


def create_query(query: str) -> int:
    now = _now()
    cursor = get_db().execute(
        "INSERT INTO query_runs (query, status, created_at, updated_at) VALUES (?, 'queued', ?, ?)",
        (query, now, now),
    )
    get_db().commit()
    return int(cursor.lastrowid)


def get_query(query_id: int) -> Optional[dict]:
    row = get_db().execute("SELECT * FROM query_runs WHERE id = ?", (query_id,)).fetchone()
    return _query_from_row(row)


def update_query(query_id: int, **fields) -> None:
    unknown = set(fields) - QUERY_UPDATE_FIELDS
    if unknown:
        raise ValueError("Unsupported query fields: " + ", ".join(sorted(unknown)))
    if not fields:
        return
    values = {}
    for field, value in fields.items():
        values[field] = json.dumps(value, ensure_ascii=False) if field in QUERY_JSON_FIELDS else value
    values["updated_at"] = _now()
    assignments = ", ".join(f"{field} = ?" for field in values)
    get_db().execute(
        f"UPDATE query_runs SET {assignments} WHERE id = ?",
        [*values.values(), query_id],
    )
    get_db().commit()


def _upsert_ai_analysis(
    connection: sqlite3.Connection, company_id: int, model: str, result: dict, now: str
) -> None:
    connection.execute(
        """INSERT INTO company_ai_analyses
           (company_id, model, result_json, generated_at)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(company_id) DO UPDATE SET
               model = excluded.model,
               result_json = excluded.result_json,
               generated_at = excluded.generated_at""",
        (company_id, model, json.dumps(result, ensure_ascii=False), now),
    )


def save_ai_analysis(company_id: int, model: str, result: dict) -> None:
    connection = get_db()
    _upsert_ai_analysis(connection, company_id, model, result, _now())
    connection.commit()


def complete_ai_analysis_run(
    run_id: int, company_id: int, model: str, result: dict
) -> None:
    connection = get_db()
    now = _now()
    try:
        _upsert_ai_analysis(connection, company_id, model, result, now)
        cursor = connection.execute(
            """UPDATE ai_analysis_runs
               SET status = 'succeeded', error_message = '', updated_at = ?
               WHERE id = ? AND company_id = ?""",
            (now, run_id, company_id),
        )
        if cursor.rowcount != 1:
            raise ValueError("AI analysis run does not match company")
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def get_ai_analysis(company_id: int) -> Optional[dict]:
    row = get_db().execute(
        "SELECT * FROM company_ai_analyses WHERE company_id = ?", (company_id,)
    ).fetchone()
    if row is None:
        return None
    analysis = dict(row)
    analysis["result"] = json.loads(analysis.pop("result_json"))
    return analysis


def create_ai_run(company_id: int) -> int:
    now = _now()
    cursor = get_db().execute(
        """INSERT INTO ai_analysis_runs
           (company_id, status, error_message, created_at, updated_at)
           VALUES (?, 'queued', '', ?, ?)""",
        (company_id, now, now),
    )
    get_db().commit()
    return int(cursor.lastrowid)


def get_ai_run(run_id: int) -> Optional[dict]:
    row = get_db().execute(
        "SELECT * FROM ai_analysis_runs WHERE id = ?", (run_id,)
    ).fetchone()
    return dict(row) if row is not None else None


def update_ai_run(run_id: int, **fields) -> None:
    unknown = set(fields) - AI_RUN_UPDATE_FIELDS
    if unknown:
        raise ValueError("Unsupported AI run fields: " + ", ".join(sorted(unknown)))
    if not fields:
        return
    values = {**fields, "updated_at": _now()}
    assignments = ", ".join(f"{field} = ?" for field in values)
    get_db().execute(
        f"UPDATE ai_analysis_runs SET {assignments} WHERE id = ?",
        [*values.values(), run_id],
    )
    get_db().commit()
