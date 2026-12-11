"""Leave totals per employee, and the Employee details table."""

import datetime as dt
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import pandas as pd

from .loader import normalize

SICK = "Sick Leave"
BUSINESS = "Business Leave"
WITHOUT_PAY = "Leave without pay"
SALARY = "Salary"
LEAVE_COLUMNS = [SICK, BUSINESS, WITHOUT_PAY]

# Checked in this order. "Without pay" goes first because ลากิจไม่รับค่าจ้าง
# (business leave, unpaid) contains ลากิจ too and must not count as paid.
_KEYWORDS = [
    (WITHOUT_PAY, ["without pay", "unpaid", "ไม่รับค่าจ้าง", "ไม่ได้รับค่าจ้าง", "ไม่รับเงิน"]),
    (SICK, ["sick leave", "ลาป่วย"]),
    (BUSINESS, ["business leave", "ลากิจ"]),
]


def classify(type_text):
    """ประเภท -> one of LEAVE_COLUMNS, or None for any other leave type."""
    text = normalize(type_text)
    for column, keywords in _KEYWORDS:
        if any(normalize(keyword) in text for keyword in keywords):
            return column
    return None


@dataclass
class Notes:
    """Everything left out of the table, so nothing is dropped silently."""

    former_employees: int = 0
    not_approved: int = 0  # requests of the three counted types only
    other_types: dict = field(default_factory=dict)  # type -> approved requests
    unknown_codes: list = field(default_factory=list)
    unreadable_days: list = field(default_factory=list)  # leave records


def build_table(employees, leave_records=None, today=None):
    """-> (DataFrame, Notes). Leave columns stay empty without leave data."""
    today = today or dt.date.today()
    notes = Notes()
    totals = defaultdict(float)
    known = {e["code"] for e in employees}
    unknown = set()
    other_types = Counter()

    for record in leave_records or []:
        column = classify(record["type"])
        if column is None:
            if record["approved"]:
                other_types[record["type"]] += 1
        elif not record["approved"]:
            notes.not_approved += 1
        elif record["code"] not in known:
            unknown.add(record["code"] or "(blank)")
        elif record["days"] is None:
            notes.unreadable_days.append(record)
        else:
            totals[record["code"], column] += record["days"]

    rows = []
    for employee in employees:
        # ISO dates compare correctly as text. The last day itself still counts.
        if employee["last_day"] and employee["last_day"] < today.isoformat():
            notes.former_employees += 1
            continue
        row = {
            "Employee Code": employee["code"],
            "Name": employee["name"],
            "Surname": employee["surname"],
            "Department": employee["department"],
            "Level": employee["level"],
            "Year of Service": employee["service"],
            SALARY: employee.get("salary"),  # not in files saved by older versions
        }
        for column in LEAVE_COLUMNS:
            row[column] = (
                None if leave_records is None
                # Hour-based requests are fractions; hide float noise.
                else round(totals[employee["code"], column], 4)
            )
        rows.append(row)

    notes.other_types = dict(other_types.most_common())
    notes.unknown_codes = sorted(unknown)
    columns = [
        "Employee Code", "Name", "Surname", "Department", "Level", "Year of Service",
        SALARY, *LEAVE_COLUMNS,
    ]
    table = pd.DataFrame(rows, columns=columns)
    numbers = [SALARY, *LEAVE_COLUMNS]
    table[numbers] = table[numbers].astype("float64")
    return table, notes
