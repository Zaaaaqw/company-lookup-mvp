import json
import sqlite3
from datetime import datetime, timezone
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


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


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
        """
    )
    get_db().commit()


def _company_from_row(row: Optional[sqlite3.Row]) -> Optional[dict]:
    if row is None:
        return None
    company = dict(row)
    company.pop("normalized_name", None)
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
