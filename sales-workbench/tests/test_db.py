import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app import create_app
from app import db as db_module
from app.db import (
    complete_ai_analysis_run,
    create_ai_run,
    create_query,
    find_company_by_name,
    get_ai_analysis,
    get_ai_run,
    get_company,
    get_query,
    init_db,
    list_recent_companies,
    save_ai_analysis,
    list_purchase_items,
    add_purchase_item,
    delete_purchase_item,
    list_company_contacts,
    add_company_contact,
    delete_company_contact,
    set_purchase_status,
    update_ai_run,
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

    def test_export_fields_migrate_and_round_trip(self):
        company_columns = {
            row["name"] for row in db_module.get_db().execute("PRAGMA table_info(companies)")
        }
        contact_columns = {
            row["name"]
            for row in db_module.get_db().execute("PRAGMA table_info(company_contacts)")
        }
        self.assertIn("project_name", company_columns)
        self.assertIn("customer_nature", company_columns)
        self.assertIn("position", contact_columns)

        company_id = upsert_company({"name": "导出字段公司"})
        db_module.update_company_sales_profile(company_id, "配电改造项目", "甲方")
        contact_id = add_company_contact(
            company_id,
            {"name": "王经理", "position": "项目经理", "contact": "0013800"},
        )

        init_db()
        init_db()

        company = get_company(company_id)
        contact = list_company_contacts(company_id)[0]
        self.assertEqual(company["project_name"], "配电改造项目")
        self.assertEqual(company["customer_nature"], "甲方")
        self.assertEqual(contact["id"], contact_id)
        self.assertEqual(contact["position"], "项目经理")
        self.assertEqual(contact["contact"], "0013800")

        with self.assertRaises(ValueError):
            db_module.update_company_sales_profile(company_id, "项目", "经销商")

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

        with self.assertRaises(ValueError):
            set_purchase_status(company_id, "跟进中")

        other_company_id = upsert_company({"name": "另一家公司"})
        self.assertFalse(delete_purchase_item(other_company_id, item_id))
        self.assertFalse(delete_company_contact(other_company_id, contact_id))

    def test_init_db_migrates_old_companies_table(self):
        # Recreate an old schema in the configured database before init_db.
        from app.db import get_db
        get_db().executescript("""
            DROP TABLE companies;
            CREATE TABLE companies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                credit_code TEXT UNIQUE,
                normalized_name TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                former_names TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT '',
                legal_representative TEXT NOT NULL DEFAULT '', registered_capital TEXT NOT NULL DEFAULT '',
                established_at TEXT NOT NULL DEFAULT '', industry TEXT NOT NULL DEFAULT '',
                company_size TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
                business_scope TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
                website TEXT NOT NULL DEFAULT '', risk_summary TEXT NOT NULL DEFAULT '{}', source_url TEXT NOT NULL DEFAULT '',
                extra_data TEXT NOT NULL DEFAULT '{}', queried_at TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
        """)
        get_db().commit()
        init_db()
        company_id = upsert_company({"name": "旧库公司"})
        self.assertEqual(get_company(company_id)["purchase_status"], "未采购")

    def test_ai_analysis_round_trips_json_and_replaces_company_result(self):
        company_id = upsert_company({"name": "分析示例公司"})
        first = {"business_summary": "旧摘要", "recommendations": []}
        latest = {"business_summary": "新摘要", "recommendations": [{"name": "产品A"}]}

        save_ai_analysis(company_id, "model-old", first)
        save_ai_analysis(company_id, "model-new", latest)

        analysis = get_ai_analysis(company_id)
        self.assertEqual(analysis["model"], "model-new")
        self.assertEqual(analysis["result"], latest)
        self.assertIsInstance(analysis["result"], dict)

    def test_ai_runs_are_created_and_updated_independently(self):
        company_id = upsert_company({"name": "运行记录示例公司"})

        first_id = create_ai_run(company_id)
        second_id = create_ai_run(company_id)
        update_ai_run(first_id, status="failed", error_message="分析失败，请稍后重试")

        self.assertNotEqual(first_id, second_id)
        self.assertEqual(get_ai_run(first_id)["status"], "failed")
        self.assertEqual(
            get_ai_run(first_id)["error_message"], "分析失败，请稍后重试"
        )
        self.assertEqual(get_ai_run(second_id)["status"], "queued")

    def test_ai_completion_rolls_back_when_commit_fails(self):
        connection = Mock()
        connection.execute.side_effect = [Mock(), Mock(rowcount=1)]
        connection.commit.side_effect = RuntimeError("commit failed")

        with patch("app.db.get_db", return_value=connection):
            with self.assertRaisesRegex(RuntimeError, "commit failed"):
                complete_ai_analysis_run(1, 2, "model", {"business_summary": "摘要"})

        connection.rollback.assert_called_once_with()

    def test_init_db_adds_ai_tables_without_losing_existing_company(self):
        company_id = upsert_company({"name": "旧库保留公司", "status": "存续"})

        init_db()
        run_id = create_ai_run(company_id)

        self.assertEqual(get_company(company_id)["status"], "存续")
        self.assertEqual(get_ai_run(run_id)["company_id"], company_id)


if __name__ == "__main__":
    unittest.main()
