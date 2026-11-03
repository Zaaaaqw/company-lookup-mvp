from datetime import date
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


HEADERS = (
    "公司名称",
    "项目名称",
    "性质",
    "状态",
    "最新沟通内容",
    "职位",
    "电话",
    "日期",
)
FIELDS = (
    "company_name",
    "project_name",
    "customer_nature",
    "purchase_status",
    "communication_content",
    "position",
    "phone",
    "date",
)
WIDTHS = (28, 24, 12, 12, 48, 18, 18, 14)


def _excel_text(value) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def build_latest_status_workbook(rows: list[dict]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "客户最新状态"
    sheet.append(HEADERS)

    header_fill = PatternFill("solid", fgColor="009B77")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row in rows:
        sheet.append([_excel_text(row.get(field, "")) for field in FIELDS])
        number = sheet.max_row
        for column in range(1, len(HEADERS) + 1):
            sheet.cell(number, column).alignment = Alignment(
                vertical="top", wrap_text=column == 5
            )
        sheet.cell(number, 7).number_format = "@"

    for index, width in enumerate(WIDTHS, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:H{sheet.max_row}"

    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def export_filename(day: date) -> str:
    return f"客户最新状态_{day.isoformat()}.xlsx"
