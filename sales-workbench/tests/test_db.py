import tempfile
import unittest
from pathlib import Path

from app import create_app
from app.db import (
    create_query,
    find_company_by_name,
    get_company,
    get_query,
    init_db,
    list_recent_companies,
    update_query,
    upsert_company,
)


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(Path(self.temp_dir.name) / "workbench.db"),
            }
        )
        self.context = self.app.app_context()
        self.context.push()
        init_db()

    def tearDown(self):
        self.context.pop()
        self.temp_dir.cleanup()

    def test_init_db_creates_required_tables(self):
        query_id = create_query("示例公司")
        company_id = upsert_company({"name": "示例公司"})

        self.assertGreater(query_id, 0)
        self.assertGreater(company_id, 0)

    def test_company_json_fields_round_trip(self):
        company_id = upsert_company(
            {
                "name": "示例公司",
                "former_names": ["旧示例公司"],
                "risk_summary": {"经营风险": 2},
                "extra_data": {"规模": "100-499人"},
            }
        )

        company = get_company(company_id)

        self.assertEqual(company["former_names"], ["旧示例公司"])
        self.assertEqual(company["risk_summary"], {"经营风险": 2})
        self.assertEqual(company["extra_data"], {"规模": "100-499人"})

    def test_upsert_updates_by_credit_code(self):
        first = upsert_company(
            {"name": "示例公司旧名", "credit_code": "TEST001", "status": "存续"}
        )
        second = upsert_company(
            {"name": "示例公司", "credit_code": "TEST001", "status": "在营"}
        )

        self.assertEqual(first, second)
        self.assertEqual(get_company(first)["name"], "示例公司")
        self.assertEqual(get_company(first)["status"], "在营")

    def test_upsert_deduplicates_normalized_name_without_credit_code(self):
        first = upsert_company({"name": " 示例科技（上海）有限公司 ", "status": "存续"})
        second = upsert_company({"name": "示例科技(上海)有限公司", "status": "在营"})

        self.assertEqual(first, second)
        self.assertEqual(get_company(first)["status"], "在营")

    def test_partial_refresh_preserves_existing_nonempty_fields(self):
        company_id = upsert_company(
            {
                "name": "示例公司",
                "credit_code": "TEST001",
                "status": "存续",
                "former_names": ["旧示例公司"],
                "risk_summary": {"经营风险": 2},
            }
        )

        upsert_company(
            {
                "name": "示例公司",
                "credit_code": "TEST001",
                "status": "",
                "former_names": [],
            }
        )
        company = get_company(company_id)

        self.assertEqual(company["status"], "存续")
        self.assertEqual(company["former_names"], ["旧示例公司"])
        self.assertEqual(company["risk_summary"], {"经营风险": 2})

    def test_find_company_by_name_uses_normalized_name(self):
        company_id = upsert_company({"name": "示例科技（上海）有限公司"})

        company = find_company_by_name("  示例科技(上海)有限公司 ")

        self.assertEqual(company["id"], company_id)

    def test_recent_companies_orders_by_latest_query(self):
        old_id = upsert_company({"name": "较早公司", "queried_at": "2026-10-11T10:00:00"})
        new_id = upsert_company({"name": "较新公司", "queried_at": "2026-10-12T10:00:00"})

        companies = list_recent_companies()

        self.assertEqual([item["id"] for item in companies], [new_id, old_id])

    def test_query_status_and_json_fields_update(self):
        query_id = create_query("示例公司")

        update_query(
            query_id,
            status="awaiting_choice",
            candidates=[{"name": "示例公司", "url": "https://example.invalid/1"}],
        )
        query = get_query(query_id)

        self.assertEqual(query["status"], "awaiting_choice")
        self.assertEqual(query["candidates"][0]["name"], "示例公司")


if __name__ == "__main__":
    unittest.main()
