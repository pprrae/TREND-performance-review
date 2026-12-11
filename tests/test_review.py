import datetime as dt
import json
import os
import pathlib
import sys

import pytest
from streamlit.testing.v1 import AppTest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from make_files import APPROVED, employee, employee_xlsx, leave_xls, leave_xlsx  # noqa: E402
from trend_review import leave, loader, store  # noqa: E402
from trend_review.leave import BUSINESS, SICK, WITHOUT_PAY  # noqa: E402

TODAY = dt.date(2026, 12, 10)


@pytest.fixture(autouse=True)
def data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("TREND_PERFORMANCE_REVIEW_DATA", str(tmp_path / "data"))


def table_for(employees, requests, make=leave_xlsx):
    people = loader.load_employees(employee_xlsx(employees))["records"]
    table, notes = leave.build_table(people, loader.load_leave(make(requests))["records"], TODAY)
    return table.set_index("Employee Code"), notes


# --- employee file ---


def test_employee_columns_come_from_the_right_headers():
    data = loader.load_employees(employee_xlsx([employee("0012")]))
    assert data["records"] == [{
        "code": "0012", "name": "Somchai", "surname": "Jaidee", "department": "IT",
        "level": "Staff", "service": "2 ปี 3 เดือน", "last_day": None,
        "salary": 25000,
    }]


def test_numeric_code_and_service():
    record = loader.load_employees(employee_xlsx([employee(1001, service=2.58333)]))["records"][0]
    assert (record["code"], record["service"]) == ("1001", "2.58")


def test_duplicate_codes_keep_the_first_row():
    data = loader.load_employees(employee_xlsx([employee("A1", "First"), employee("a1", "Second")]))
    assert [r["name"] for r in data["records"]] == ["First"]
    assert data["duplicates"] == ["A1"]


@pytest.mark.parametrize("value, expected", [
    (dt.datetime(2026, 4, 10), dt.date(2026, 4, 10)),
    (dt.datetime(2569, 4, 10), dt.date(2026, 4, 10)),
    (46122, dt.date(2026, 4, 10)),
    ("10/04/2026", dt.date(2026, 4, 10)),
    ("10/04/2569", dt.date(2026, 4, 10)),
    ("10/04/69", dt.date(2026, 4, 10)),
    ("10 Apr 2026", dt.date(2026, 4, 10)),
    ("2026-04-10 00:00", dt.date(2026, 4, 10)),
    ("-", None), (None, None), ("31/02/2026", None), (0, None),
])
def test_dates(value, expected):
    assert loader.as_date(value) == expected


def test_former_employees_are_hidden_after_their_last_day():
    table, notes = table_for([
        employee("STAYS"),
        employee("TODAY", last_day=dt.datetime(2026, 12, 10)),
        employee("FUTURE", last_day="31/12/2569"),
        employee("LEFT", last_day="09/12/2026"),
        employee("LEFT_BE", last_day="09/12/2569"),
    ], [("LEFT", "ลาป่วย", 1, APPROVED)])
    assert list(table.index) == ["STAYS", "TODAY", "FUTURE"]
    assert notes.former_employees == 2
    assert notes.unknown_codes == []  # LEFT is hidden, not unknown


def test_unreadable_last_day_is_reported():
    data = loader.load_employees(employee_xlsx([employee("A1", last_day="99/99/2026")]))
    assert data["bad_last_days"] == ["A1"]


# --- leave file ---


@pytest.mark.parametrize("text, expected", [
    ("Sick Leave", SICK), ("ลาป่วย", SICK), ("ลาป่วย (Sick leave)", SICK),
    ("Annual sick  LEAVE", SICK),
    ("Business Leave", BUSINESS), ("ลากิจ", BUSINESS), ("ลากิจได้รับค่าจ้าง", BUSINESS),
    ("Leave without pay", WITHOUT_PAY), ("ลาไม่รับค่าจ้าง", WITHOUT_PAY),
    ("ลากิจไม่รับค่าจ้าง", WITHOUT_PAY), ("ลาโดยไม่ได้รับค่าจ้าง", WITHOUT_PAY),
    ("Business leave without pay", WITHOUT_PAY),
    ("ลาพักร้อน", None), ("Annual Leave", None), ("ลาคลอด", None),
])
def test_leave_types(text, expected):
    assert leave.classify(text) == expected


@pytest.mark.parametrize("make", [leave_xlsx, leave_xls])
@pytest.mark.parametrize("days", [0.125, 0.5, 1, 1.5, 59, 60, 61])
def test_day_counts_survive_date_formatting(make, days):
    records = loader.load_leave(make([("A1", "ลาป่วย", days, APPROVED.strftime("%d/%m/%Y"))]))["records"]
    assert records[0]["days"] == days


@pytest.mark.parametrize("value, expected", [
    ("1.5", 1.5), ("2 วัน", 2), (".5", 0.5), ("1 day", 1), ("ครึ่งวัน", None), ("", None),
])
def test_day_counts_as_text(value, expected):
    assert loader.as_days(value) == expected


def test_totals():
    table, notes = table_for([employee("0012"), employee("0013"), employee("0014")], [
        ("0012", "ลาป่วย", 1, APPROVED),
        ("0012", "Sick Leave", 0.5, APPROVED),
        ("0012", "ลากิจ", 2, APPROVED),
        ("0012", "ลากิจไม่รับค่าจ้าง", 3, APPROVED),
        ("0012", "ลาพักร้อน", 5, APPROVED),
        ("0012", "ลาป่วย", 10, None),          # not approved
        ("0012", "ลาป่วย", 10, "รออนุมัติ"),    # pending
        ("0013", "Business Leave", 0.25, APPROVED),
        ("0013", "ลาป่วย", "ครึ่งวัน", APPROVED),
        ("12", "ลาป่วย", 7, APPROVED),         # not the same code as 0012
    ])
    assert table.loc["0012", leave.LEAVE_COLUMNS].tolist() == [1.5, 2, 3]
    assert table.loc["0013", leave.LEAVE_COLUMNS].tolist() == [0, 0.25, 0]
    assert table.loc["0014", leave.LEAVE_COLUMNS].tolist() == [0, 0, 0]
    assert notes.not_approved == 2
    assert notes.other_types == {"ลาพักร้อน": 1}
    assert notes.unknown_codes == ["12"]
    assert [r["row"] for r in notes.unreadable_days] == [12]


def test_period():
    assert loader.load_leave(leave_xlsx([("A1", "ลาป่วย", 1, APPROVED)]))["period"] == "01/01/2569 - 31/12/2569"


# --- salary ---


@pytest.mark.parametrize("value, expected", [
    (25000, 25000), (25000.5, 25000.5), (0, 0), ("25000", 25000),
    ("25,000", 25000), ("1,250,000.75", 1250000.75), ("฿25,000", 25000),
    (" 25,000.00 บาท ", 25000), (None, None), ("", None), ("-", None),
    ("25,00", None), ("ตามตกลง", None), (-5, None), (True, None),
])
def test_salary_values(value, expected):
    assert loader.as_salary(value) == expected


def test_unreadable_salaries_are_listed_but_blank_ones_are_not():
    data = loader.load_employees(employee_xlsx([
        employee("A1", salary="ตามตกลง"), employee("A2", salary=None), employee("A3", salary="-"),
    ]))
    assert data["bad_salaries"] == ["A1"]


def test_file_without_salaries_still_loads():
    data = loader.load_employees(employee_xlsx([employee("A1")], without=["เงินเดือน"]))
    assert data["has_salary"] is False and data["records"][0]["salary"] is None
    assert data["bad_salaries"] == []


def test_salary_is_hidden_until_asked_for():
    app = upload(open_app(), 0, "emp.xlsx", employee_xlsx([employee("A1", salary="31,500")]))
    assert leave.SALARY not in shown(app)
    app.toggle(key="show_salaries").set_value(True).run()
    assert shown(app)[leave.SALARY].tolist() == [31500]
    assert leave.SALARY not in shown(open_app())  # hidden again next time
    upload(app, 0, "e.xlsx", employee_xlsx([employee("A1")], without=["เงินเดือน"]))
    assert any("no เงินเดือน column" in w.value for w in app.warning)


def test_data_saved_before_salaries_were_kept():
    data = loader.load_employees(employee_xlsx([employee("A1")]))
    del data["has_salary"], data["bad_salaries"], data["records"][0]["salary"]
    store.save("employees", data, "old.xlsx")
    app = open_app()
    assert "Upload the employee file again" in " ".join(i.value for i in app.info)
    app.toggle(key="show_salaries").set_value(True).run()
    assert not app.exception and shown(app)[leave.SALARY].isna().all()


# --- wrong files ---


def test_swapped_and_bad_files_are_explained():
    people, requests = employee_xlsx([employee("A1")]), leave_xlsx([("A1", "ลาป่วย", 1, APPROVED)])
    with pytest.raises(loader.LoadError, match="leave details file"):
        loader.load_employees(requests)
    with pytest.raises(loader.LoadError, match="employee file"):
        loader.load_leave(people)
    with pytest.raises(loader.LoadError, match="not an Excel file"):
        loader.load_employees(b"hello")
    with pytest.raises(loader.LoadError, match="could not be opened"):
        loader.load_employees(b"PK\x03\x04broken")
    with pytest.raises(loader.LoadError, match="no employees"):
        loader.load_employees(employee_xlsx([]))
    with pytest.raises(loader.LoadError, match="no leave requests"):
        loader.load_leave(leave_xlsx([]))


@pytest.mark.parametrize("name, load, message", [
    ("employee example.xlsx", loader.load_employees, "no employees"),
    ("leave details example.xlsx", loader.load_leave, "no leave requests"),
])
def test_real_headers_are_recognised(name, load, message):
    """The real examples are header-only: every column must be found, so the
    only complaint left is that there are no rows."""
    path = ROOT / name
    if not path.exists():
        pytest.skip("example file not on this PC")
    with pytest.raises(loader.LoadError, match=message):
        load(path.read_bytes())


# --- storage and pages ---


def open_app():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert not app.exception
    return app


def upload(app, index, name, data):
    app.file_uploader[index].upload(name, data, "application/octet-stream").run()
    assert not app.exception
    return app


def shown(app):
    return app.dataframe[0].value.set_index("Employee Code")


def test_upload_persist_and_replace():
    app = open_app()
    assert not app.dataframe
    upload(app, 0, "emp.xlsx", employee_xlsx([employee("A1"), employee("A2")]))
    assert shown(app)[SICK].isna().all()  # no leave file yet: blank, not 0
    upload(app, 1, "leave.xlsx", leave_xlsx([("A1", "ลาป่วย", 1.5, APPROVED)]))
    assert shown(app)[SICK].tolist() == [1.5, 0]

    # A new session is what reopening the program amounts to.
    app = open_app()
    assert shown(app)[SICK].tolist() == [1.5, 0]

    # New leave file replaces the old totals and leaves employees alone.
    upload(app, 1, "leave2.xlsx", leave_xlsx([("A2", "ลาป่วย", 3, APPROVED)]))
    assert shown(app)[SICK].tolist() == [0, 3]
    upload(app, 0, "emp2.xlsx", employee_xlsx([employee("A2")]))
    assert shown(open_app())[SICK].to_dict() == {"A2": 3}

    # A bad file changes nothing.
    upload(app, 0, "bad.xlsx", b"hello")
    assert "not changed" in app.error[0].value
    assert list(shown(open_app()).index) == ["A2"]


def test_sensitive_columns_are_never_saved():
    app = upload(open_app(), 0, "emp.xlsx", employee_xlsx([employee("A1")]))
    upload(app, 1, "leave.xlsx", leave_xlsx([("A1", "ลาป่วย", 1, APPROVED)]))
    files = os.listdir(store.data_dir())
    assert sorted(files) == ["employees.json", "leave.json"]
    for name in files:
        text = pathlib.Path(store.data_dir(), name).read_text(encoding="utf-8")
        assert json.loads(text)["records"] and "SECRET" not in text and "WRONG" not in text


def test_damaged_saved_data_is_reported_and_replaceable():
    upload(open_app(), 0, "emp.xlsx", employee_xlsx([employee("A1")]))
    pathlib.Path(store.data_dir(), "employees.json").write_text("{oops")
    app = open_app()
    assert "can't be read" in app.error[0].value
    upload(app, 0, "emp.xlsx", employee_xlsx([employee("A1")]))
    assert list(shown(app).index) == ["A1"]
