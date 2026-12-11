"""Reading the two HR exports (employee, leave details).

Cells are read raw, with Excel's number formats ignored, because the leave
export formats its day-count column ``ลา (วัน)`` as a *date*: read the usual
way, 1.5 days arrives as "1 Jan 1900 12:00", and 60 days can't be told apart
from 59 (Excel believes 29 Feb 1900 existed). Raw, they are simply 1.5 and 60.

Only the columns the app needs are ever returned. The employee export also
has columns for passwords, ID numbers and bank accounts, and the leave export
has leave reasons; those never leave this module.
"""

import datetime as dt
import io
import re
import unicodedata
import warnings

import openpyxl
import xlrd
from openpyxl.utils.datetime import from_excel, to_excel

# Headers sit at row 3 in both exports; leave room for extra title rows.
HEADER_SEARCH_ROWS = 20


class LoadError(Exception):
    """The file can't be used. The message is shown to the user as is."""


# --- workbook -> raw rows ------------------------------------------------


def read_sheets(data):
    """Excel bytes -> one list of rows per sheet, cells left raw."""
    # Judged by content: exports are sometimes named .xls but are really .xlsx.
    try:
        if data[:4] == b"PK\x03\x04":
            return _read_xlsx(data)
        if data[:4] == b"\xd0\xcf\x11\xe0":
            return _read_xls(data)
    except Exception as exc:
        raise LoadError(f"Excel file could not be opened ({exc}).") from exc
    raise LoadError("This is not an Excel file. Please upload an .xlsx or .xls file.")


def _read_xlsx(data):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # unsupported data-validation extensions
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            # Read-only sheets are parsed lazily, so clearing these now stops
            # openpyxl turning date-formatted numbers into datetimes.
            book._date_formats = {}
            book._timedelta_formats = {}
            sheets = []
            for sheet in book.worksheets:
                sheet.reset_dimensions()  # some exports declare a wrong size
                sheets.append([list(row) for row in sheet.iter_rows(values_only=True)])
            return sheets
        finally:
            book.close()


def _read_xls(data):
    book = xlrd.open_workbook(file_contents=data)
    ignored = (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR)
    return [
        [
            [None if c.ctype in ignored else c.value for c in sheet.row(i)]
            for i in range(sheet.nrows)
        ]
        for sheet in book.sheets()
    ]


# --- cells ---------------------------------------------------------------


def as_text(value):
    """Cell -> clean string. Blank cells -> ''. 1001.0 -> '1001'."""
    if value is None:
        return ""
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(round(value, 2))
    return str(value).strip()


def as_code(value):
    """Employee code -> comparison key. Text, so leading zeros survive."""
    return as_text(value).upper()


def as_days(value):
    """``ลา (วัน)`` -> float, or None when it isn't a day count."""
    if isinstance(value, (dt.datetime, dt.time)):
        value = to_excel(value)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)\s*(?:วัน|days?)?", as_text(value), re.I)
    return float(match.group(1)) if match else None


def as_salary(value):
    """``เงินเดือน`` -> number, or None when blank or not an amount."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if value >= 0 else None
    text = re.sub(r"^฿|(฿|บาท|thb)$", "", normalize(value))
    if re.fullmatch(r"(\d+|\d{1,3}(,\d{3})+)(\.\d+)?", text):
        return float(text.replace(",", ""))
    return None


def as_date(value):
    """Cell -> date, or None. Accepts Excel dates and DD/MM/YYYY or
    '10 Apr 2022' text, in either Christian or Buddhist years."""
    if isinstance(value, dt.datetime):
        return _christian(value.year, value.month, value.day)
    if isinstance(value, dt.date):
        return _christian(value.year, value.month, value.day)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < 1:
            return None
        try:
            parsed = from_excel(value)
        except (ValueError, OverflowError):
            return None
        return _christian(parsed.year, parsed.month, parsed.day)

    text = as_text(value)
    match = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)", text)
    if match:
        return _christian(*(int(g) for g in match.groups()))
    match = re.match(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})(?!\d)", text)
    if match:
        day, month, year = (int(g) for g in match.groups())
        return _christian(year, month, day)
    match = re.match(r"(\d{1,2})[ \-]([A-Za-z]{3})[A-Za-z]*[ \-](\d{4})(?!\d)", text)
    if match:
        months = "jan feb mar apr may jun jul aug sep oct nov dec".split()
        name = match.group(2).lower()
        if name in months:
            return _christian(int(match.group(3)), months.index(name) + 1, int(match.group(1)))
    return None


def _christian(year, month, day):
    if year < 50:
        year += 2000  # 26 -> 2026
    elif year < 100:
        year += 2500  # 69 -> 2569, converted below
    if year > 2400:
        year -= 543
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


# --- headers -------------------------------------------------------------


def normalize(name):
    """Header -> comparison key: no spaces or case, and no mai ek, since the
    export itself spells ชื่อ both with and without it (``ชือภาษาหลัก``)."""
    text = unicodedata.normalize("NFC", as_text(name)).lower()
    text = text.replace("ํา", "ำ")  # two-part sara am -> one
    return re.sub(r"[\s​﻿่]", "", text)


def _find_header_row(sheets, *wanted):
    """(rows, index) of the first row having every ``wanted`` header, or None."""
    targets = {normalize(w) for w in wanted}
    for rows in sheets:
        for index, row in enumerate(rows[:HEADER_SEARCH_ROWS]):
            if targets <= {normalize(cell) for cell in row}:
                return rows, index
    return None


def _cell(row, column):
    return row[column] if column < len(row) else None


def _require(columns, file_label):
    missing = [name for name, column in columns.items() if column is None]
    if missing:
        raise LoadError(
            f"The {file_label} file is missing these columns: {', '.join(missing)}."
        )


# --- employee file -------------------------------------------------------


def load_employees(data):
    """Employee export bytes -> {"records": [...], "duplicates": [...]}."""
    sheets = read_sheets(data)
    found = _find_header_row(sheets, "รหัสพนักงาน")
    if found is None:
        if _find_header_row(sheets, "รหัส", "ประเภท"):
            raise LoadError(
                "This looks like the leave details file. "
                "Please upload it in the other box."
            )
        raise LoadError("Column รหัสพนักงาน was not found. Is this the employee file?")
    rows, top = found

    # Headers span two rows with merged cells: a group (ชือภาษาหลัก) over
    # sub-headers (คำนำหน้า, ชื่อ, นามสกุล). Only a merged block's first cell
    # holds the text, so the group carries over to the sub-headers after it.
    top_row = rows[top]
    sub_row = rows[top + 1] if top + 1 < len(rows) else []
    headers = []
    group = ""
    for column in range(max(len(top_row), len(sub_row))):
        group = normalize(_cell(top_row, column)) or group
        headers.append((group, normalize(_cell(sub_row, column))))

    def find(name, in_group=None):
        target = normalize(name)
        for column, (group, sub) in enumerate(headers):
            if (sub or group) == target and (
                in_group is None or normalize(in_group) in group
            ):
                return column
        return None

    columns = {
        "รหัสพนักงาน": find("รหัสพนักงาน"),
        "ชื่อ (ชื่อภาษาหลัก)": find("ชื่อ", "ภาษาหลัก"),
        "นามสกุล (ชื่อภาษาหลัก)": find("นามสกุล", "ภาษาหลัก"),
        "แผนก": find("แผนก"),
        "ระดับตำแหน่ง": find("ระดับตำแหน่ง"),
        "อายุงาน": find("อายุงาน"),
        "วันทำงานวันสุดท้าย": find("วันทำงานวันสุดท้าย"),
    }
    _require(columns, "employee")
    code, name, surname, department, level, service, last_day = columns.values()
    # Not required: HR can also export this file without salaries.
    salary = find("เงินเดือน")

    records, duplicates, bad_last_days, bad_salaries, seen = [], [], [], [], set()
    for row in rows[top + 2:]:
        key = as_code(_cell(row, code))
        if not key:
            continue
        if key in seen:
            duplicates.append(key)
            continue
        seen.add(key)
        leaving = as_date(_cell(row, last_day))
        if leaving is None and re.search(r"\d", as_text(_cell(row, last_day))):
            bad_last_days.append(key)
        salary_cell = None if salary is None else _cell(row, salary)
        amount = as_salary(salary_cell)
        if amount is None and as_text(salary_cell) not in ("", "-"):
            bad_salaries.append(key)
        records.append({
            "code": key,
            "name": as_text(_cell(row, name)),
            "surname": as_text(_cell(row, surname)),
            "department": as_text(_cell(row, department)),
            "level": as_text(_cell(row, level)),
            "service": as_text(_cell(row, service)),
            "last_day": leaving.isoformat() if leaving else None,
            "salary": amount,
        })
    if not records:
        raise LoadError("The employee file has headers but no employees in it.")
    return {
        "records": records,
        "duplicates": sorted(set(duplicates)),
        "bad_last_days": bad_last_days,
        "has_salary": salary is not None,
        "bad_salaries": bad_salaries,
    }


# --- leave details file --------------------------------------------------


def load_leave(data):
    """Leave export bytes -> {"records": [...], "period": "..."}.

    One record per request, kept whole rather than totalled, so a change to
    how types are grouped applies to data that is already saved.
    """
    sheets = read_sheets(data)
    found = _find_header_row(sheets, "รหัส", "ประเภท")
    if found is None:
        if _find_header_row(sheets, "รหัสพนักงาน"):
            raise LoadError(
                "This looks like the employee file. Please upload it in the other box."
            )
        raise LoadError(
            "Columns รหัส and ประเภท were not found. Is this the leave details file?"
        )
    rows, top = found

    headers = [normalize(cell) for cell in rows[top]]

    def find(name):
        target = normalize(name)
        return headers.index(target) if target in headers else None

    columns = {
        "รหัส": find("รหัส"),
        "ประเภท": find("ประเภท"),
        "ลา (วัน)": find("ลา (วัน)"),
        "วันที่อนุมัติ": find("วันที่อนุมัติ"),
    }
    _require(columns, "leave details")
    code, kind, days, approved = columns.values()

    records = []
    for number, row in enumerate(rows[top + 1:], start=top + 2):
        key, type_text = as_code(_cell(row, code)), as_text(_cell(row, kind))
        if not type_text or normalize(type_text) == normalize("ประเภท"):
            continue  # blank line, total line, or a header repeated mid-file
        count = as_days(_cell(row, days))
        records.append({
            "row": number,
            "code": key,
            "type": type_text,
            "days": count,
            "days_text": as_text(_cell(row, days)) if count is None else "",
            # A real date always has a digit; '-' or a "pending" word doesn't.
            "approved": bool(re.search(r"\d", as_text(_cell(row, approved)))),
        })
    if not records:
        raise LoadError("The leave details file has headers but no leave requests in it.")
    return {"records": records, "period": _period(rows[:top])}


def _period(title_rows):
    """'01/01/2569 - 31/12/2569' from the report's title line, or ''."""
    text = " ".join(as_text(cell) for row in title_rows for cell in row)
    dates = re.findall(r"\d{1,2}/\d{1,2}/\d{4}", text)
    return f"{dates[0]} - {dates[1]}" if len(dates) >= 2 else ""
