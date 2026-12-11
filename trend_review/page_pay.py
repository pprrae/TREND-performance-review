"""Bonus and Payroll pages: (rate of the grade x salary) + adjust = result."""

import copy

import pandas as pd
import streamlit as st

from . import pay, rounds, share, store, summary
from .criteria import GRADES
from .page_evaluation import choose_round, remembered

ALL = ""  # never a department: blank ones are called "(no department)"


def render_bonus():
    _render(pay.BONUS)


def render_payroll():
    _render(pay.PAYROLL)


def _render(kind):
    st.title(kind.title)
    try:
        current = rounds.current()
        if current["managed"]:
            st.info(f"{kind.title} is worked out by HR, on HR's PC.")
            return
        _view(kind, current)
    except store.StoreError as exc:
        st.error(f"The saved data can't be read ({exc}).")


def _view(kind, current):
    left, right = st.columns(2)
    with left:
        document = choose_round(current)
    rates = document[kind.rates]
    if rates is None or document["managed"]:
        st.info(
            f"Round {document['name']} was closed before the {kind.title} page was added "
            "to the program, so what is needed to calculate it was not kept."
        )
        return
    people, without = rounds.split_by_criteria(rounds.people(document))
    if not people:
        st.info(
            "Upload the employee file on the Employee details page first."
            if document["people"] is None else "This round has no employees to show."
        )
        return
    with right:
        department = remembered(
            "Department", [ALL, *sorted({p["department"] for p in people})],
            "pay_department", format_func=lambda d: d or "All departments",
        )
    if department != ALL:
        people = [p for p in people if p["department"] == department]
        without = [p for p in without if p["department"] == department]

    results = {p["code"]: summary.combined(document, p) for p in people}
    rows = pay.rows(kind, people, results, rates, rounds.salaries(document),
                    document[kind.adjustments])

    payroll = kind is pay.PAYROLL
    st.write(
        ("Increase: " if payroll else "Bonus months: ")
        + ", ".join(
            f"**{letter}** {rates[letter]:g}{kind.unit}" for _, letter, _ in GRADES
        )
    )
    st.caption(
        ("Result = (% x salary) + adjust. New salary = salary + result. " if payroll
         else "Result = (bonus months x salary) + adjust. ")
        + ("This round is closed, so nothing here changes any more."
           if document["closed_at"]
           else f"Change the {'percentages' if payroll else 'months'} on the Config page.")
    )
    if payroll and not document["closed_at"]:
        st.caption(
            "Before you upload an employee file that already has the new salaries, save "
            "this as Excel or close the round. Otherwise the increase is added twice."
        )
    # Off each time the program opens, as evaluators may share this screen.
    show = st.toggle(
        f"Show salaries and {'increases' if payroll else 'bonuses'}",
        key=f"show_{kind.rates}",
    )
    if show:
        _totals(kind, rows)
    # Without any score there is nothing to adjust yet, and the round may not
    # have been saved, so there would be nowhere to keep an adjustment.
    if show and not document["closed_at"] and any(r["Grade"] for r in rows):
        st.caption(
            f"Type in the Adjust column to add to the {kind.pay.lower()}, or a negative "
            "amount such as -500 to reduce it. It is saved as you type."
        )
        _table_to_adjust(kind, document, rows)
    else:
        _table(kind, rows, show)
    _left_out(kind, rows, without)
    below_zero = [r["Name"] for r in rows if (r["Result"] or 0) < 0]
    if show and below_zero:
        st.warning("The result is below 0. Please check Adjust for: " + ", ".join(below_zero))
    if show:
        _save_excel(kind, document, department, rows)


def _totals(kind, rows):
    if kind is pay.PAYROLL:
        figures = [
            ("Total salary now", pay.total(rows, "Salary")),
            ("Total increase", pay.total(rows)),
            ("Total new salary", pay.total(rows, pay.NEW_SALARY)),
        ]
        for column, (label, value) in zip(st.columns(len(figures)), figures):
            column.metric(label, f"{value:,.2f}", help="Only employees with a result.")
        return
    left, right = st.columns(2)
    left.metric("Total bonus", f"{pay.total(rows):,.2f}")
    right.metric(
        "Employees with a bonus",
        f"{sum((r['Result'] or 0) > 0 for r in rows)} of {len(rows)}",
    )


def _frame(kind, rows):
    numbers = ["Final score", kind.rate, *kind.amounts]
    return pd.DataFrame(rows).astype(dict.fromkeys(numbers, "float64"))


def _look(kind, rows):
    """What both kinds of table have in common."""
    return {
        "hide_index": True, "width": "stretch", "placeholder": "–",
        "height": min(600, 38 + 35 * len(rows)),
        "column_config": {
            # Short headings, so that the result fits without scrolling sideways.
            "Employee Code": st.column_config.TextColumn("Code"),
            "Final score": st.column_config.NumberColumn("Score", format="%.2f"),
            kind.rate: st.column_config.NumberColumn(
                "%" if kind is pay.PAYROLL else "Months", format="%g"
            ),
            "Salary": st.column_config.NumberColumn(format="localized"),
            kind.pay: st.column_config.NumberColumn(
                format="localized", help=f"{kind.rate} x salary"
            ),
            "Adjust": st.column_config.NumberColumn(format="localized", step=0.01),
            "Result": st.column_config.NumberColumn(
                format="localized", help=f"{kind.pay} + adjust"
            ),
            pay.NEW_SALARY: st.column_config.NumberColumn(
                format="localized", help="Salary + result"
            ),
        },
    }


def _table(kind, rows, show):
    table = _frame(kind, rows)
    st.dataframe(
        table if show else table.drop(columns=kind.amounts), **_look(kind, rows)
    )


def _table_to_adjust(kind, document, rows):
    """Like the ratings table, always drawn from what is saved, with the saving
    done first, in a callback: see _score_table in page_evaluation.py."""
    codes = [r["Employee Code"] for r in rows]
    # The browser reports edits by row number, so another order is another table.
    key = "|".join([kind.adjustments, document["id"], *codes])
    if key not in st.session_state:
        # A table just opened has no edits yet, so none have been seen.
        st.session_state.pop(f"{key}|seen", None)
    table = _frame(kind, rows)
    st.data_editor(
        table,
        key=key,
        on_change=_save_adjustments, args=(kind, document["id"], codes, key),
        disabled=[column for column in table.columns if column != "Adjust"],
        **_look(kind, rows),
    )
    problem = st.session_state.get(f"{key}|error")
    if problem:
        st.error(f"This adjustment could not be saved: {problem}")


def _save_adjustments(kind, round_id, codes, key):
    edits = st.session_state[key]["edited_rows"]
    seen = st.session_state.get(f"{key}|seen", {})
    changes = {
        codes[int(row)]: cells["Adjust"]
        for row, cells in edits.items()
        if "Adjust" in cells and seen.get(row) != cells
    }
    try:
        if changes:
            rounds.set_adjustments(round_id, kind.adjustments, changes)
    except (OSError, ValueError, store.StoreError) as exc:
        st.session_state[f"{key}|error"] = str(exc)
    else:
        st.session_state[f"{key}|seen"] = copy.deepcopy(edits)
        st.session_state.pop(f"{key}|error", None)


def _left_out(kind, rows, without):
    """Everyone whose result is blank, or may still change."""
    what = kind.pay.lower()

    def names(note):
        return ", ".join(r["Name"] for r in rows if r["Note"] == note)

    if names(pay.NO_SALARY):
        st.warning(
            f"No {what}, because the employee file has no salary for them: "
            + names(pay.NO_SALARY)
        )
    if names(pay.NOT_FINAL):
        st.caption(
            "Not final, because not all their evaluators are done and the grade can "
            "still change: " + names(pay.NOT_FINAL)
        )
    if names(pay.NO_SCORE):
        st.caption(f"No {what} yet, because they have no score: " + names(pay.NO_SCORE))
    if without:
        st.caption(
            f"No grade, so no {what} is calculated, because their level has no criteria: "
            + ", ".join(f"{p['name']} ({p['level'] or 'no level'})" for p in without)
        )


def _save_excel(kind, document, department, rows):
    if st.button("Save as Excel", type="primary"):
        name = share.file_name(
            kind.title, document, department or "All departments", "xlsx"
        )
        try:
            path = share.save_to_downloads(name, pay.workbook(kind, rows))
        except OSError as exc:
            st.error(f"Could not save the file: {exc}")
        else:
            st.success(f"Saved: `{path}`")
    st.caption("Anyone who has the file can read the salaries, so send it privately.")
