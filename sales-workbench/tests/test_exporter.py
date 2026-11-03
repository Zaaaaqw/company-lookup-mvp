import tempfile
import unittest
from datetime import date
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from app import create_app
from app import db as db_module
from app import sales


class ExportQueryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(Path(self.temp.name) / "export.db"),
                "DATA_DIR": self.temp.name,
            }
        )
        self.context = self.app.app_context()
        self.context.push()
        db_module.init_db()

    def tearDown(self):
        self.context.pop()
        self.temp.cleanup()

    def add_communication(self, company_id, contact_id, contact_name, occurred_at, content):
        sales.insert_communication(
            company_id,
            (contact_id, contact_name, occurred_at, "电话", content, ""),
        )
        db_module.get_db().commit()

    def test_one_row_uses_latest_communication_and_current_contact(self):
        company_id = db_module.upsert_company(
            {"name": "最新状态公司", "queried_at": "2026-11-03T02:50:57+00:00"}
        )
        db_module.update_company_sales_profile(company_id, "园区配电项目", "总包")
        db_module.set_purchase_status(company_id, "已采购")
        contact_id = db_module.add_company_contact(
            company_id,
            {"name": "王经理", "position": "项目经理", "contact": "0013800"},
        )
        self.add_communication(
            company_id, contact_id, "王经理", "2026-11-01T09:00", "以前的沟通"
        )
        self.add_communication(
            company_id, contact_id, "王经理", "2026-11-02T10:00", "同时间较早记录"
        )
        self.add_communication(
            company_id, contact_id, "王经理", "2026-11-02T10:00", "最终最新沟通"
        )

        rows = db_module.list_latest_status_export()

        self.assertEqual(
            rows,
            [
                {
                    "company_name": "最新状态公司",
                    "project_name": "园区配电项目",
                    "customer_nature": "总包",
                    "purchase_status": "采购",
                    "communication_content": "最终最新沟通",
                    "position": "项目经理",
                    "phone": "0013800",
                    "date": "2026-11-02",
                }
            ],
        )

    def test_no_communication_and_deleted_contact_have_safe_blanks(self):
        no_record = db_module.upsert_company(
            {"name": "尚未沟通公司", "queried_at": "2026-11-03T18:23:00+00:00"}
        )
        deleted = db_module.upsert_company(
            {"name": "联系人已删除公司", "queried_at": "2026-11-03T01:00:00+00:00"}
        )
        contact_id = db_module.add_company_contact(
            deleted, {"name": "李经理", "position": "总工", "contact": "示例电话"}
        )
        self.add_communication(
            deleted, contact_id, "李经理", "2026-11-02T15:30", "保留的沟通内容"
        )
        db_module.delete_company_contact(deleted, contact_id)

        rows = {
            row["company_name"]: row for row in db_module.list_latest_status_export()
        }

        self.assertEqual(rows["尚未沟通公司"]["communication_content"], "")
        self.assertEqual(rows["尚未沟通公司"]["position"], "")
        self.assertEqual(rows["尚未沟通公司"]["phone"], "")
        self.assertEqual(rows["尚未沟通公司"]["date"], "2026-11-04")
        self.assertEqual(rows["联系人已删除公司"]["communication_content"], "保留的沟通内容")
        self.assertEqual(rows["联系人已删除公司"]["position"], "")
        self.assertEqual(rows["联系人已删除公司"]["phone"], "")
        self.assertEqual(rows["联系人已删除公司"]["date"], "2026-11-02")

    def test_export_filter_matches_literal_search_stage_and_has_no_page_limit(self):
        for index in range(25):
            company_id = db_module.upsert_company(
                {"name": f"筛选%_公司{index:02d}", "queried_at": "2026-11-03T08:00:00+00:00"}
            )
            db_module.get_db().execute(
                "UPDATE companies SET sales_stage='已报价' WHERE id=?", (company_id,)
            )
        other = db_module.upsert_company({"name": "筛选%_其他阶段"})
        db_module.get_db().execute(
            "UPDATE companies SET sales_stage='待联系' WHERE id=?", (other,)
        )
        db_module.get_db().commit()

        rows = db_module.list_latest_status_export("%_公司", "已报价")

        self.assertEqual(len(rows), 25)
        self.assertTrue(all("%_公司" in row["company_name"] for row in rows))


class WorkbookExportTest(unittest.TestCase):
    def test_workbook_has_fixed_layout_text_safety_and_formatting(self):
        from app.exporter import build_latest_status_workbook, export_filename

        content = build_latest_status_workbook(
            [
                {
                    "company_name": "=危险公司",
                    "project_name": "+改造项目",
                    "customer_nature": "甲方",
                    "purchase_status": "采购",
                    "communication_content": "@最新沟通\n第二行",
                    "position": "-项目经理",
                    "phone": "0013800",
                    "date": "2026-11-03",
                }
            ]
        )

        workbook = load_workbook(BytesIO(content), data_only=False)
        sheet = workbook["客户最新状态"]
        self.assertEqual(
            [cell.value for cell in sheet[1]],
            ["公司名称", "项目名称", "性质", "状态", "最新沟通内容", "职位", "电话", "日期"],
        )
        self.assertEqual(
            [cell.value for cell in sheet[2]],
            ["'=危险公司", "'+改造项目", "甲方", "采购", "'@最新沟通\n第二行", "'-项目经理", "0013800", "2026-11-03"],
        )
        self.assertTrue(all(sheet.cell(2, column).data_type == "s" for column in range(1, 9)))
        self.assertEqual(sheet["G2"].number_format, "@")
        self.assertTrue(sheet["E2"].alignment.wrap_text)
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertEqual(sheet.auto_filter.ref, "A1:H2")
        self.assertTrue(sheet["A1"].font.bold)
        self.assertIsNotNone(sheet["A1"].fill.fgColor.rgb)
        self.assertGreater(sheet.column_dimensions["E"].width, sheet.column_dimensions["A"].width)
        self.assertEqual(export_filename(date(2026, 11, 3)), "客户最新状态_2026-11-03.xlsx")

    def test_empty_workbook_contains_only_headers(self):
        from app.exporter import build_latest_status_workbook

        workbook = load_workbook(BytesIO(build_latest_status_workbook([])))
        sheet = workbook["客户最新状态"]

        self.assertEqual(sheet.max_row, 1)
        self.assertEqual(sheet.max_column, 8)
        self.assertEqual(sheet.auto_filter.ref, "A1:H1")


if __name__ == "__main__":
    unittest.main()
