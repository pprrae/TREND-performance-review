"""Made-up exports, laid out like the real ones. No real people in here."""

import datetime as dt
import io

import openpyxl
import xlwt

# (group, sub-header, field). Traps included: the ชือ spelling, the second
# ชื่อ/นามสกุล pair, ตำแหน่ง as both group and sub-header, and the
# อายุงานจากวันที่โอนย้าย column beside อายุงาน.
EMPLOYEE_HEADERS = [
    ("รหัสพนักงาน", None, "code"),
    ("ชือภาษาหลัก", "คำนำหน้า", None),
    (None, "ชื่อ", "name"),
    (None, "นามสกุล", "surname"),
    ("ชื่อภาษารอง", "คำนำหน้า", None),
    (None, "ชื่อ", "wrong"),
    (None, "นามสกุล", "wrong"),
    ("ชื่อเล่น", None, "wrong"),
    ("รหัสผ่าน\n(ใส่ว่างหากไม่ต้องการเปลี่ยน)", None, "secret"),
    ("ตำแหน่ง", "รหัสหัวหน้างาน", "wrong"),
    (None, "แผนก", "department"),
    (None, "ระดับตำแหน่ง", "level"),
    (None, "ตำแหน่ง", "wrong"),
    ("การเข้าทำงาน", "เริ่มงาน", None),
    (None, "วันทำงานวันสุดท้าย", "last_day"),
    ("อายุงานจากวันที่โอนย้าย", None, "wrong"),
    ("อายุงาน", None, "service"),
    ("ประเภทเงินเดือน", None, "wrong"),
    ("กลุ่มเงินเดือน", None, "wrong"),
    ("เงินเดือน", None, "salary"),
    ("เลขที่บัญชี", None, "secret"),
]

LEAVE_HEADERS = [
    "No", "รหัส", "ชื่อ", "สาขา", "แผนก", "ตำแหน่ง", "ประเภท", "ลาตั้งแต่",
    "ถึงวันที่", "ตัวเลือกการลา", "ลา", "ลา (วัน)", "เหตุผล", "วันที่ทำรายการ",
    "ผู้อนุมัติ", "วันที่อนุมัติ",
]
APPROVED = dt.datetime(2026, 2, 1, 9, 30)


def employee(code, name="Somchai", **fields):
    return {"code": code, "name": name, "surname": "Jaidee", "department": "IT",
            "level": "Staff", "service": "2 ปี 3 เดือน", "wrong": "WRONG",
            "salary": 25000, "secret": "SECRET", **fields}


def _save(book):
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def employee_xlsx(employees, without=()):
    """``without``: headers to leave out."""
    headers = [h for h in EMPLOYEE_HEADERS if h[0] not in without]
    book = openpyxl.Workbook()
    sheet = book.active
    sheet["A1"] = "FT001"
    sheet["A2"] = "* Key Field\n- ระบบจะสร้างรหัสพนักงานใหม่หากไม่พบรหัสดังกล่าวในระบบ"
    for column, (group, sub, key) in enumerate(headers, start=1):
        sheet.cell(3, column, group)
        sheet.cell(4, column, sub)
        for row, person in enumerate(employees, start=6):  # row 5 is blank
            sheet.cell(row, column, person.get(key))
    return _save(book)


def leave_rows(requests):
    """requests: (code, type, days, approved_at)"""
    for number, (code, kind, days, approved) in enumerate(requests, start=1):
        yield [number, code, "ชื่อ", None, None, None, kind, None, None, None,
               "x", days, "SECRET REASON", None, None, approved]


def leave_xlsx(requests, days_format="mm-dd-yy"):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet["A1"] = "รายละเอียดการลา ข้อมูลตั้งแต่ 01/01/2569 - 31/12/2569"
    for column, header in enumerate(LEAVE_HEADERS, start=1):
        sheet.cell(3, column, header)
    for row, values in enumerate(leave_rows(requests), start=4):
        for column, value in enumerate(values, start=1):
            sheet.cell(row, column, value)
        sheet.cell(row, 12).number_format = days_format  # as the real export does
    return _save(book)


def leave_xls(requests):
    book = xlwt.Workbook()
    sheet = book.add_sheet("Sheet1")
    date = xlwt.easyxf(num_format_str="mm-dd-yy")
    for column, header in enumerate(LEAVE_HEADERS):
        sheet.write(2, column, header)
    for row, values in enumerate(leave_rows(requests), start=3):
        for column, value in enumerate(values):
            if value is not None:
                sheet.write(row, column, value, *([date] if column in (11, 15) else []))
    return _save(book)
