"""Config page: the round, the criteria weights, who evaluates whom, and
the bonus months and payroll percentages."""

import pandas as pd
import streamlit as st

from . import pay, rounds, store
from .criteria import CRITERIA, GRADES, LEVELS, level_key
from .scoring import weight_total_ok

SLOTS = range(1, rounds.MAX_EVALUATORS + 1)
NOTE = "config_note"
NAMES_PROBLEM = "config_names_problem"
CLEARED = "config_cleared"


def render():
    st.title("Config")
    try:
        document = rounds.current()
        everyone = rounds.people(document)
    except store.StoreError as exc:
        st.error(f"The saved data can't be read ({exc}).")
        return

    note = st.session_state.pop(NOTE, None)
    if note:
        st.toast(note, icon="✅")  # the page is long; this shows wherever you are
    cleared = st.session_state.pop(CLEARED, None)
    if cleared:
        st.success(cleared)
    if document["managed"]:
        st.info(
            f"Round {document['name']} was set up by HR, so these settings are view-only. "
            "To change them, ask HR for a new setup file."
        )
        _stop_managed(document)
        _weights_view_only(document)
        return

    _round_section(document)
    st.divider()
    _weights_section(document)
    st.divider()
    _evaluators_section(document, everyone)
    st.divider()
    _rates_section(
        document, pay.BONUS, "Bonus months",
        "Result = (bonus months x salary) + adjust, on the Bonus page.",
    )
    st.divider()
    _rates_section(
        document, pay.PAYROLL, "Payroll increase (%)",
        "Result = (% x salary) + adjust, on the Payroll page.",
    )


def _version(name):
    return st.session_state.get(f"config_{name}_version", 0)


def _redraw(name):
    """Give a table a new key, so it starts again from the data behind it."""
    st.session_state[f"config_{name}_version"] = _version(name) + 1


def _save(document, note):
    """Save, then rerun to show the result. Returns only on failure."""
    try:
        rounds.save(document)
    except OSError as exc:
        st.error(f"Could not save: {exc}")
        return
    st.session_state[NOTE] = note
    st.rerun()


# --- round ---------------------------------------------------------------


def _round_section(document):
    st.subheader("Evaluation round")
    _round_name(document)
    _new_round(document)
    if rounds.has_content(document):
        _clear_setup(document)


def _round_name(document):
    with st.form("config_round", border=False):
        left, right = st.columns([3, 1], vertical_alignment="bottom")
        name = left.text_input("Current round", value=document["name"], max_chars=60)
        if right.form_submit_button("Rename", width="stretch") and name.strip():
            document["name"] = name.strip()
            _save(document, f"Round renamed to {document['name']}.")


def _new_round(document):
    with st.expander("Start a new round"):
        if not any(any(r.values()) for r in document["ratings"].values()):
            st.write(
                f"Round {document['name']} has no ratings yet, so there is nothing to "
                "close. Rename it above instead."
            )
            return
        st.write(
            f"This closes round {document['name']}. Its results stay available in "
            "Evaluation, but can no longer be changed. The new round starts with the "
            "same weights, evaluators, bonus months and payroll percentages, and no "
            "ratings."
        )
        with st.form("config_new_round", border=False):
            name = st.text_input("Name of the new round", max_chars=60).strip()
            sure = st.checkbox(f"Close round {document['name']} for good")
            if st.form_submit_button("Start new round"):
                if not name:
                    st.error("Please enter a name.")
                elif name in {r["name"] for r in rounds.to_choose_from(document)}:
                    st.error(f"There is already a round called {name}.")
                elif not sure:
                    st.error("Please tick the box to confirm.")
                else:
                    try:
                        rounds.start_new(name)
                    except OSError as exc:
                        st.error(f"Could not save: {exc}")
                        return
                    _redraw("assign")
                    st.session_state.pop("config_assign_base", None)
                    st.session_state[NOTE] = f"Round {name} started."
                    st.rerun()


def _rated(document):
    """How many employees have ratings, from any evaluator."""
    return len({
        code for given in document["ratings"].values()
        for code, ratings in given.items() if ratings
    })


def _clear_setup(document):
    with st.expander("Clear this setup"):
        st.write(
            f"For when round {document['name']} was only a test, or was set up by accident "
            "on an evaluator's PC. A setup file from HR can only be opened after this."
        )
        st.write(
            f"It removes the evaluators ({len(document['evaluators'])}) and who they "
            f"score, and all ratings (employees rated: {_rated(document)}), comments and "
            "adjustments of this round. The employee files, weights, bonus months, "
            "payroll percentages and closed rounds stay."
        )
        st.warning(
            "If you are HR and have already sent setup files for this round, the scores "
            "that come back can't be imported any more."
        )
        _clear_form(
            document, "Clear this setup",
            f"Clear the setup and ratings of round {document['name']}",
            "The setup is cleared. To open a setup file from HR, go to Evaluation > "
            "Share files.",
        )


def _stop_managed(document):
    """On an evaluator's PC: the way back to a PC with settings of its own."""
    with st.expander("Stop using HR's setup"):
        st.write(
            "For when this PC should do HR's work: set the weights, choose the evaluators "
            "and collect the scores. Evaluators don't need this."
        )
        st.write(
            f"It takes HR's round {document['name']} off this PC, with its employees and "
            f"all ratings (employees rated: {_rated(document)}) and comments. Config can "
            "then be changed, starting from the weights below and without evaluators. "
            "Closed rounds and uploaded employee files stay."
        )
        st.warning(
            "Have the ratings on this PC been sent to HR? If not, first create the score "
            "file in Evaluation > Share files and send it."
        )
        st.caption(
            "This starts a separate round. It doesn't take over the round on HR's PC: "
            "score files for that round can't be imported here."
        )
        _clear_form(
            document, "Stop using HR's setup",
            f"Take HR's round {document['name']} and its ratings off this PC",
            "This PC no longer uses HR's setup. Upload the employee file on the Employee "
            "details page if it isn't there yet, then add the evaluators below.",
        )


def _clear_form(document, label, confirm, done):
    with st.form("config_clear", border=False):
        sure = st.checkbox(confirm)
        if not st.form_submit_button(label):
            return
        if not sure:
            st.error("Please tick the box to confirm.")
            return
        try:
            backup = rounds.clear(document)
        except OSError as exc:
            st.error(f"Nothing was cleared: {exc}")
            return
    st.session_state.pop("config_assign_base", None)
    _redraw("assign")
    _redraw("names")
    st.session_state[CLEARED] = f"{done} A copy of what was cleared is kept in `{backup}`."
    st.rerun()


# --- criteria weights ----------------------------------------------------


def _weights_table(level, weights):
    return pd.DataFrame(
        [(c.name, c.category, float(weights[c.id])) for c in CRITERIA[level]],
        columns=["Criterion", "Category", "Weight (%)"],
        index=[c.id for c in CRITERIA[level]],
    )


WEIGHT_COLUMNS = {
    "Criterion": st.column_config.TextColumn(width="large"),
    "Category": st.column_config.TextColumn(width="medium"),
    "Weight (%)": st.column_config.NumberColumn(min_value=0, max_value=100, width="small"),
}


def _weights_section(document):
    st.subheader("Criteria weights")
    st.caption(
        "Each level must add up to 100%. A criterion set to 0% doesn't have to be rated. "
        f"Changes also apply to ratings already given in round {document['name']}."
    )
    for level, tab in zip(LEVELS, st.tabs(list(LEVELS.values()))):
        with tab:
            _weights_editor(document, level)


def _weights_editor(document, level):
    saved = document["weights"][level]
    # "Reset" only fills the table in; it counts once saved.
    draft_key = f"config_weights_{level}_draft"
    edited = st.data_editor(
        _weights_table(level, st.session_state.get(draft_key, saved)),
        key=f"config_weights_{level}_{_version(level)}",
        hide_index=True,
        disabled=["Criterion", "Category"],
        column_config=WEIGHT_COLUMNS,
        width="stretch",
    )
    values = edited["Weight (%)"].fillna(0).astype(float)
    total, valid = values.sum(), weight_total_ok(values)
    per_category = values.groupby(edited["Category"], sort=False).sum()
    parts = ", ".join(f"{name} {value:g}%" for name, value in per_category.items())
    if valid:
        st.write(f"Total **100%** ({parts})")
    else:
        st.error(f"Total is {total:g}%. It must be 100% before you can save.")

    changed = any(abs(values[cid] - saved[cid]) > 1e-9 for cid in values.index)
    left, right, _ = st.columns([1, 1, 3])
    if left.button(
        "Save weights", key=f"config_weights_{level}_save", type="primary",
        disabled=not (valid and changed), width="stretch",
    ):
        st.session_state.pop(draft_key, None)
        _redraw(level)
        document["weights"][level] = values.to_dict()
        _save(document, f"{LEVELS[level]} weights saved.")
    defaults = {c.id: c.weight for c in CRITERIA[level]}
    if right.button("Reset to default", key=f"config_weights_{level}_reset", width="stretch"):
        st.session_state[draft_key] = defaults
        _redraw(level)
        st.rerun()
    if changed and valid:
        st.caption("Not saved yet.")


def _weights_view_only(document):
    st.subheader("Criteria weights")
    for level, tab in zip(LEVELS, st.tabs(list(LEVELS.values()))):
        tab.dataframe(
            _weights_table(level, document["weights"][level]),
            hide_index=True, column_config=WEIGHT_COLUMNS, width="stretch",
        )


# --- evaluators ----------------------------------------------------------


def _evaluators_section(document, everyone):
    st.subheader("Evaluators")
    new_names = _names_form(document, everyone)
    # Shown here, next to the button: below the long table it goes unnoticed.
    problem = st.session_state.pop(NAMES_PROBLEM, None)
    if problem:
        st.error(problem)

    people, without = rounds.split_by_criteria(everyone)
    if not everyone:
        st.info("Upload the employee file on the Employee details page to assign evaluators.")
    edited = _assignment_table(document, people) if people else None
    if without:
        st.caption(
            "Not evaluated, because their level has no criteria: "
            + ", ".join(f"{p['name']} ({p['level'] or 'no level'})" for p in without)
        )

    # Handled last, so changes not yet saved in the table above carry over.
    if new_names is not None:
        before = dict(document["evaluators"])
        try:
            rounds.update_evaluators(document, new_names)
        except ValueError as exc:
            problem = f"Nothing was saved.\n\n{exc}"
            if "can't be removed" in problem:
                problem += (
                    "\n\nIf this whole round was only a test, use \"Clear this setup\" at the "
                    "top of this page instead."
                )
            st.session_state[NAMES_PROBLEM] = problem
            _redraw("names")  # names that were taken out come back
            st.rerun()
        if edited is not None:
            renamed = {
                name: document["evaluators"].get(eid) for eid, name in before.items()
            }
            for slot in SLOTS:
                column = f"Evaluator {slot}"
                edited[column] = edited[column].map(lambda n: renamed.get(n))
            st.session_state["config_assign_base"] = edited
            _redraw("assign")
        _redraw("names")
        _save(document, "Evaluator list saved.")


def _names_form(document, everyone):
    """Returns the new [(id, name)] list when the user adds or saves names."""
    st.write("**1. Who gives scores**")
    saved = list(document["evaluators"].items())
    taken = set(document["evaluators"].values())
    with st.form("config_add_name", border=False, clear_on_submit=True):
        left, right = st.columns([3, 1], vertical_alignment="bottom")
        added = left.selectbox(
            "Add an evaluator",
            sorted({p["name"] for p in everyone} - taken),
            index=None,
            placeholder="Choose an employee, or type any other name",
            accept_new_options=True,
        )
        if right.form_submit_button("Add", width="stretch") and added:
            return [*saved, (None, added)]
    if not saved:
        return None

    table = pd.DataFrame(saved, columns=["id", "Name"])
    # Only renaming and deleting here: typing into the empty row that
    # num_rows="dynamic" offers loses the first letters.
    edited = st.data_editor(
        table,
        key=f"config_names_{_version('names')}",
        num_rows="delete",
        hide_index=True,
        column_order=["Name"],
        column_config={"Name": st.column_config.TextColumn(width="large", max_chars=80)},
    )
    st.caption(
        "To fix a spelling, edit the name; ratings are kept. To remove someone, tick the "
        "row and press the bin icon. Then save."
    )
    names = [
        (eid, None if pd.isna(name) else name)
        for eid, name in zip(edited["id"], edited["Name"])
    ]
    return names if st.button("Save names", disabled=names == saved) else None


def _assignment_rows(document, people):
    rows = []
    for person in people:
        row = {
            "Employee Code": person["code"], "Name": person["name"],
            "Department": person["department"], "Level": person["level"],
        }
        pairs = document["assignments"].get(person["code"], [])
        for slot in SLOTS:
            eid, weight = pairs[slot - 1] if slot <= len(pairs) else (None, None)
            row[f"Evaluator {slot}"] = document["evaluators"].get(eid)
            row[f"% {slot}"] = weight
        rows.append(row)
    table = pd.DataFrame(rows)
    for slot in SLOTS:
        table[f"Evaluator {slot}"] = table[f"Evaluator {slot}"].astype("object")
        table[f"% {slot}"] = table[f"% {slot}"].astype("float64")
    return table


def _assignment_table(document, people):
    st.write("**2. Who scores each employee**")
    names = list(document["evaluators"].values())
    if not names:
        st.caption("Add at least one name above first.")
        return None
    # Filled-in values wait here until saved.
    base = st.session_state.get("config_assign_base")
    if base is None or list(base["Employee Code"]) != [p["code"] for p in people]:
        base = _assignment_rows(document, people)

    fill = _fill_form(people, names)
    config = {
        "Employee Code": st.column_config.TextColumn("Code", width="small"),
    }
    for slot in SLOTS:
        config[f"Evaluator {slot}"] = st.column_config.SelectboxColumn(options=names)
        config[f"% {slot}"] = st.column_config.NumberColumn(
            min_value=0, max_value=100, width="small"
        )
    edited = st.data_editor(
        base,
        key=f"config_assign_{_version('assign')}",
        hide_index=True,
        placeholder="–",
        disabled=["Employee Code", "Name", "Department", "Level"],
        column_config=config,
        width="stretch",
        height=min(600, 38 + 35 * len(base)),
    )

    if fill:
        department, level, chosen = fill
        mask = pd.Series(True, index=edited.index)
        if department:
            mask &= edited["Department"] == department
        if level:
            mask &= edited["Level"].map(level_key) == level
        for slot, (name, weight) in zip(SLOTS, chosen):
            edited.loc[mask, f"Evaluator {slot}"] = name
            edited.loc[mask, f"% {slot}"] = weight if name else None
        st.session_state["config_assign_base"] = edited
        _redraw("assign")
        st.rerun()

    _assignment_save(document, edited)
    return edited


def _fill_form(people, names):
    """Returns (department, level, [(name, weight), ...]) when pressed."""
    with st.expander("Fill in many employees at once"):
        with st.form("config_fill", border=False):
            left, right = st.columns(2)
            department = left.selectbox(
                "Department", sorted({p["department"] for p in people}),
                index=None, placeholder="All departments",
            )
            level = right.selectbox(
                "Level", list(LEVELS), index=None, placeholder="All levels",
                format_func=LEVELS.get,
            )
            chosen = []
            for slot, column, weight in zip(SLOTS, st.columns(len(SLOTS)), (50, 50, 0)):
                name = column.selectbox(
                    f"Evaluator {slot}", names, index=None, placeholder="None"
                )
                share = column.number_input(
                    f"Weight {slot} (%)", min_value=0.0, max_value=100.0,
                    value=float(weight), step=5.0, format="%g",
                )
                chosen.append((name, share))
            if st.form_submit_button("Fill the table below"):
                problem = rounds.check_assignment([pair for pair in chosen if pair[0]])
                if problem is None:
                    return department, level, chosen
                st.error(f"Not filled in: {problem}.")
    return None


def read_assignments(table, evaluators):
    """Edited table -> ({code: [[evaluator id, %], ...]}, [problem, ...])"""
    ids = {name: eid for eid, name in evaluators.items()}
    assignments, problems = {}, []
    for row in table.to_dict("records"):
        pairs = []
        stray = False
        for slot in SLOTS:
            name, weight = row[f"Evaluator {slot}"], row[f"% {slot}"]
            weight = 0.0 if pd.isna(weight) else float(weight)
            if name in ids:
                pairs.append([ids[name], weight])
            elif weight:
                stray = True
        problem = "a weight has no evaluator" if stray else rounds.check_assignment(pairs)
        if problem:
            problems.append(f"{row['Name']}: {problem}")
        elif pairs:
            assignments[row["Employee Code"]] = pairs
    return assignments, problems


def _assignment_save(document, edited):
    assignments, problems = read_assignments(edited, document["evaluators"])
    if problems:
        more = [f"and {len(problems) - 8} more"] if len(problems) > 8 else []
        st.error(
            "Please fix these before saving:\n"
            + "".join(f"\n- {line}" for line in problems[:8] + more)
        )
    shown = set(edited["Employee Code"])
    before = {c: p for c, p in document["assignments"].items() if c in shown}
    changed = assignments != before
    if st.button("Save evaluators", type="primary", disabled=bool(problems) or not changed):
        # People not in the table (left, or level without criteria) keep theirs.
        others = {c: p for c, p in document["assignments"].items() if c not in shown}
        document["assignments"] = others | assignments
        st.session_state.pop("config_assign_base", None)
        _redraw("assign")
        _save(document, "Evaluators saved.")
    if changed and not problems:
        st.warning("These changes are not saved yet.")
    missing = len(edited) - len(assignments) - len(problems)
    if missing:
        st.caption(f"Employees without an evaluator: {missing}")


# --- bonus months and payroll percentages --------------------------------


def _rates_section(document, kind, title, formula):
    st.subheader(title)
    st.caption(
        f"{formula} The same for every level and department. "
        f"Changes apply to round {document['name']} and the rounds after it."
    )
    with st.form(f"config_{kind.rates}", border=False):
        rates = {
            letter: column.number_input(
                f"Grade {letter}", min_value=0.0, step=0.5, format="%g",
                value=float(document[kind.rates][letter]), help=meaning,
            )
            for column, (_, letter, meaning) in zip(st.columns(len(GRADES)), GRADES)
        }
        if st.form_submit_button(f"Save {title[0].lower()}{title[1:]}", type="primary"):
            document[kind.rates] = rates
            _save(document, f"{title} saved.")
