"""Employee details page: upload the two exports, see the combined table."""

import datetime as dt

import streamlit as st

from . import leave, loader, store

UPLOADS = [
    (store.EMPLOYEES, "Employee file", loader.load_employees),
    (store.LEAVE, "Leave details file", loader.load_leave),
]
MAX_LISTED = 30


def render():
    st.title("Employee details")

    documents = {}
    replaced = False
    for column, (kind, label, parse) in zip(st.columns(2), UPLOADS):
        with column:
            replaced |= _upload_box(kind, label, parse)
            documents[kind] = _saved(kind, label)
    if replaced:
        st.rerun()  # redraw with the upload boxes emptied

    employees, leave_data = documents[store.EMPLOYEES], documents[store.LEAVE]
    if employees is None:
        st.info("Upload the employee file to see the table.")
        return

    table, notes = leave.build_table(
        employees["records"], leave_data["records"] if leave_data else None
    )
    st.subheader(f"Employees ({len(table)})")
    if leave_data is None:
        st.info("Upload the leave details file to fill in the leave columns.")
    # Off each time the program opens, as evaluators may share this screen.
    if not st.toggle("Show salaries", key="show_salaries"):
        table = table.drop(columns=leave.SALARY)
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        placeholder="–",
        height=min(600, 38 + 35 * max(len(table), 1)),
        column_config={
            name: st.column_config.NumberColumn(help="Total approved days")
            for name in leave.LEAVE_COLUMNS
        } | {leave.SALARY: st.column_config.NumberColumn(format="localized")},
    )
    _show_notes(notes, employees)


def _upload_box(kind, label, parse):
    """Returns True when a new file has just replaced the saved data."""
    # Changing the key empties the box once its file has been saved.
    version_key, note_key = f"{kind}_version", f"{kind}_note"
    version = st.session_state.get(version_key, 0)
    upload = st.file_uploader(label, type=["xlsx", "xls"], key=f"{kind}_{version}")
    if upload is None:
        note = st.session_state.pop(note_key, None)
        if note:
            st.success(note)
        return False
    try:
        content = parse(upload.getvalue())
        store.save(kind, content, upload.name)
    except loader.LoadError as exc:
        st.error(f"{exc} The saved data was not changed.")
        return False
    except OSError as exc:
        st.error(f"Could not save the data: {exc}")
        return False
    st.session_state[version_key] = version + 1
    st.session_state[note_key] = f"Saved {upload.name} (rows: {len(content['records']):,})"
    return True


def _saved(kind, label):
    try:
        document = store.load(kind)
    except store.StoreError as exc:
        st.error(f"The saved data can't be read ({exc}). Please upload the file again.")
        return None
    if document is None:
        st.caption("Nothing saved yet.")
        return None
    uploaded = dt.datetime.fromisoformat(document["uploaded_at"])
    text = f"Saved: {document['file_name']}, uploaded {uploaded:%d/%m/%Y %H:%M}"
    if document.get("period"):
        text += f", leave period {document['period']}"
    st.caption(text)
    return document


def _listed(items):
    text = ", ".join(str(item) for item in items[:MAX_LISTED])
    extra = len(items) - MAX_LISTED
    return f"{text} and {extra} more" if extra > 0 else text


def _show_notes(notes, employees):
    # Problems that may make the figures wrong.
    if notes.unreadable_days:
        st.warning(
            "These leave rows were not counted because ลา (วัน) is not a number: "
            + _listed([
                f"row {r['row']} ({r['code']}: {r['days_text'] or 'blank'})"
                for r in notes.unreadable_days
            ])
        )
    if notes.unknown_codes:
        st.warning(
            "These codes have leave but are not in the employee file: "
            + _listed(notes.unknown_codes)
        )
    if employees.get("duplicates"):
        st.warning(
            "These codes appear more than once in the employee file; the first "
            "row was used: " + _listed(employees["duplicates"])
        )
    if employees.get("bad_last_days"):
        st.warning(
            "วันทำงานวันสุดท้าย could not be read for these employees, so they are "
            "still shown: " + _listed(employees["bad_last_days"])
        )

    if "has_salary" not in employees:
        st.info(
            "Salaries are not saved yet. Upload the employee file again to add them. "
            "Evaluations are kept."
        )
    elif not employees["has_salary"]:
        st.warning("The employee file has no เงินเดือน column, so salaries are blank.")
    if employees.get("bad_salaries"):
        st.warning(
            "เงินเดือน could not be read for these employees, so it is blank: "
            + _listed(employees["bad_salaries"])
        )

    # Left out on purpose.
    if notes.former_employees:
        st.caption(f"Employees who have left, hidden: {notes.former_employees:,}")
    if notes.not_approved:
        st.caption(f"Leave requests without approval, not counted: {notes.not_approved:,}")
    if notes.other_types:
        st.caption(
            "Other leave types, not counted: "
            + _listed([f"{name} ({count:,})" for name, count in notes.other_types.items()])
        )
