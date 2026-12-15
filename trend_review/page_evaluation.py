"""Evaluation page: give ratings, see results, exchange files."""

import copy

import pandas as pd
import streamlit as st

from . import printout, rounds, share, store, summary
from .criteria import CRITERIA, GRADES, LEVELS, level_key
from .leave import LEAVE_COLUMNS
from .scoring import as_rating, grade, round_score, score

VIEWS = ["Score", "Results", "Summary", "Share files"]
NOTE = "evaluation_note"
TO_RATE = "Still to rate"
ALL = "everyone"  # can't be an employee code: those are in capitals
# Orange that stays readable with the app's light and dark text.
MARK_STYLE = "background-color: #ffb74d; color: #31333f"

# A person's column must fit a year of service such as "12 ปี, 11 เดือน, 25 วัน".
CRITERION_WIDTH, WEIGHT_WIDTH, PERSON_WIDTH = 430, 70, 140


def render():
    st.title("Evaluation")
    try:
        document = rounds.current()
        everyone = rounds.people(document)
    except store.StoreError as exc:
        st.error(f"The saved data can't be read ({exc}).")
        return

    view = st.segmented_control(
        "View", VIEWS, default=VIEWS[0], label_visibility="collapsed",
        key="evaluation_view",
    ) or VIEWS[0]
    note = st.session_state.pop(NOTE, None)
    if note:
        st.success(note)
    if view == "Score":
        _score_view(document, everyone)
    elif view == "Results":
        _results_view(document)
    elif view == "Summary":
        _summary_view(document)
    else:
        _share_view(document)


def remembered(label, options, key, **kwargs):
    """A selectbox whose choice survives switching views and pages (Streamlit
    forgets a widget as soon as it isn't drawn)."""
    memory = f"{key}_memory"
    previous = st.session_state.get(memory)
    index = options.index(previous) if previous in options else 0
    choice = st.selectbox(label, options, index=index, key=key, **kwargs)
    st.session_state[memory] = choice
    return choice


def _by_level(people):
    """[(level key, its people)], in the order of the criteria file."""
    for level in LEVELS:
        group = [p for p in people if level_key(p["level"]) == level]
        if group:
            yield level, sorted(group, key=lambda p: p["code"])


def _people_columns(people):
    """Column settings: keyed by code, since two people may share a name."""
    names = [p["name"] for p in people]
    return {
        p["code"]: (
            p["name"] if names.count(p["name"]) == 1 else f"{p['name']} ({p['code']})"
        )
        for p in people
    }


# --- score ---------------------------------------------------------------


def _score_view(document, everyone):
    if not everyone:
        st.info(
            "Upload the employee file on the Employee details page. If HR sent you a "
            "setup file, open it in Share files instead."
        )
        return
    people, _ = rounds.split_by_criteria(everyone)
    mine = {
        eid: [p for p in people if p["code"] in rounds.assigned_to(document, eid)]
        for eid in document["evaluators"]
    }
    evaluators = [eid for eid, assigned in mine.items() if assigned]
    if not evaluators:
        st.info("Choose who evaluates each employee on the Config page first.")
        return

    left, right = st.columns(2)
    with left:
        evaluator = remembered(
            "Evaluator", evaluators, "evaluation_evaluator",
            format_func=document["evaluators"].get,
        )
    assigned = mine[evaluator]
    done = {}  # department -> [True or False for each employee]
    for person in assigned:
        done.setdefault(person["department"], []).append(
            summary.own_score(document, evaluator, person).done
        )
    with right:
        department = remembered(
            "Department", sorted(done), "evaluation_department",
            format_func=lambda d: _department_label(d, done[d]),
        )

    finished = sum(map(sum, done.values()))
    # Drawn before the tables, in one go: a line filled in later makes everything
    # below it jump each time a rating is typed.
    st.caption(
        f"Round {document['name']}. {document['evaluators'][evaluator]} has finished "
        f"{finished} of {len(assigned)} employees, all departments together. "
        "Ratings are saved as you type. Other evaluators' ratings and comments are not "
        "shown here."
    )
    for level, group in _by_level([p for p in assigned if p["department"] == department]):
        st.subheader(f"{LEVELS[level]} ({len(group)})")
        _guide(level)
        _score_table(document, evaluator, department, level, group)
        _comment_boxes(document, evaluator, group)


def _department_label(department, done):
    if all(done):
        return f"{department} (finished)"
    return f"{department} ({sum(done)} of {len(done)} finished)"


def _score_table(document, evaluator, department, level, group):
    codes = [p["code"] for p in group]
    labels = _people_columns(group)
    weights = document["weights"][level]
    key = "ratings_" + "|".join([document["id"], evaluator, department, level, *codes])

    # Always drawn from what is saved, never from an earlier copy: when the page
    # is left in the middle of typing, the browser can forget the edits made so
    # far, and the table must then still show (and keep) every rating. For the
    # same reason _save_ratings runs first, as a callback: the browser drops an
    # edit that equals the table it was given, so that table must be up to date.
    ids = [c.id for c in CRITERIA[level]]
    table = pd.DataFrame(
        {
            "Criterion": [c.name for c in CRITERIA[level]],
            "Weight": [f"{weights[cid]:g}%" for cid in ids],
            **{
                code: pd.array(
                    [rounds.ratings_of(document, evaluator, code).get(cid) for cid in ids],
                    dtype="Int64",
                )
                for code in codes
            },
        },
        index=ids,
    )
    edited = st.data_editor(
        table,
        key=key,
        on_change=_save_ratings, args=(document["id"], evaluator, ids, key),
        hide_index=True,
        placeholder="–",
        width="content",
        disabled=["Criterion", "Weight"],
        column_config={
            "Criterion": st.column_config.TextColumn(width=CRITERION_WIDTH, pinned=True),
            "Weight": st.column_config.TextColumn(width=WEIGHT_WIDTH, pinned=True),
            **{
                # No min/max here: the table would quietly turn a mistyped 7
                # into a 5. invalid_ratings() reports it instead.
                code: st.column_config.NumberColumn(
                    label, step=1, width=PERSON_WIDTH, help="1 to 5"
                )
                for code, label in labels.items()
            },
        },
    )

    problem = st.session_state.get(f"{key}_error")
    if problem:
        st.error(f"These ratings could not be saved: {problem}")

    invalid = invalid_ratings(edited, codes)
    if invalid:
        st.error(
            "Ratings must be 1, 2, 3, 4 or 5. These are not counted:\n"
            + "".join(
                f"\n- {labels[code]}, criterion {criterion.split('.')[1]}: {value:g}"
                for code, criterion, value in invalid
            )
        )

    rows = {name: {} for name in ("Score", "Grade", "Criteria rated", TO_RATE, *LEAVE_COLUMNS)}
    unfinished = set()
    for person in group:
        code = person["code"]
        result = score(level, rounds.ratings_of(document, evaluator, code), weights)
        final = round_score(result.exact) if result.done else None
        rows["Score"][code] = f"{final:.2f}" if result.done else "–"
        rows["Grade"][code] = grade(final)[0] if result.done else "–"
        rows["Criteria rated"][code] = f"{result.rated} of {result.needed}"
        rows[TO_RATE][code] = _still_to_rate(result)
        if result.rated and result.missing:
            unfinished.add(code)
        for column in LEAVE_COLUMNS:
            days = person["leave"].get(column)
            rows[column][code] = "–" if days is None else f"{days:g}"
    for column in LEAVE_COLUMNS:
        rows[f"{column} (days)"] = rows.pop(column)
    # Missing from rounds closed, and setup files made, before it was added.
    rows["Year of Service"] = {p["code"]: p.get("service") or "–" for p in group}
    _below_the_table(rows, labels, unfinished)


def _still_to_rate(result):
    if not result.missing:
        return "–"
    if not result.rated:
        return "all"
    if len(result.missing) > 6:  # wouldn't fit
        return f"{len(result.missing)} criteria"
    return ", ".join(criterion.split(".")[1] for criterion in result.missing)


def _save_ratings(round_id, evaluator, ids, key):
    edits = st.session_state[key]["edited_rows"]
    changes = typed_ratings(edits, st.session_state.get(f"{key}_seen", {}), ids)
    try:
        if changes:
            rounds.set_ratings(round_id, evaluator, changes)
    except (OSError, ValueError, store.StoreError) as exc:
        st.session_state[f"{key}_error"] = str(exc)
    else:
        st.session_state[f"{key}_seen"] = copy.deepcopy(edits)
        st.session_state.pop(f"{key}_error", None)


def typed_ratings(edits, seen, ids):
    """What was typed since the last time -> [(employee code, criterion id,
    rating or None)]. ``edits`` and ``seen`` are the table's edited_rows, now
    and last time: {row number: {employee code: value}}.

    Only cells that are in ``edits`` count. One that has disappeared from it was
    forgotten by the browser, not cleared: clearing leaves a None.
    """
    missing = object()
    return [
        (code, ids[int(row)], as_rating(value))
        for row, cells in edits.items()
        for code, value in cells.items()
        if seen.get(row, {}).get(code, missing) != value
    ]


def invalid_ratings(table, codes):
    """Filled cells that aren't 1-5 -> [(employee code, criterion id, value)]"""
    return [
        (code, criterion, table.at[criterion, code])
        for code in codes
        for criterion in table.index
        if not pd.isna(table.at[criterion, code])
        and as_rating(table.at[criterion, code]) is None
    ]


def _below_the_table(rows, labels, unfinished):
    """Read-only rows, with columns as wide as those of the table above.
    Employees in ``unfinished`` get their missing criteria marked: the ratings
    themselves can't be, as Streamlit doesn't colour cells that can be edited."""
    table = pd.DataFrame(
        [{"": name, **values} for name, values in rows.items()], columns=["", *labels]
    )
    style = pd.DataFrame("", index=table.index, columns=table.columns)
    style.loc[table[""] == TO_RATE, list(unfinished)] = MARK_STYLE
    st.dataframe(
        table.style.apply(lambda _: style, axis=None),
        hide_index=True,
        width="content",
        column_config={
            "": st.column_config.TextColumn(
                width=CRITERION_WIDTH + WEIGHT_WIDTH, pinned=True
            ),
            **{
                code: st.column_config.TextColumn(
                    label, width=PERSON_WIDTH, alignment="right"
                )
                for code, label in labels.items()
            },
        },
    )


def _comment_boxes(document, evaluator, group):
    st.markdown("**Comments**")
    st.caption("Saved when you click outside the box.")
    columns = st.columns(2)
    for i, (code, label) in enumerate(_people_columns(group).items()):
        key = "|".join(["comment", document["id"], evaluator, code])
        with columns[i % 2]:
            st.text_area(
                # The saved text must be passed as ``value`` every time. If the
                # browser forgets the box's contents, it falls back to this; with
                # an empty value, that would erase the comment.
                label, value=rounds.comment_of(document, evaluator, code),
                key=key, height=110,
                placeholder="Evidence, strengths, what to improve",
                on_change=_save_comment, args=(document["id"], evaluator, code, key),
            )
            problem = st.session_state.get(f"{key}|error")
            if problem:
                st.error(f"This comment could not be saved: {problem}")


def _save_comment(round_id, evaluator, code, key):
    try:
        rounds.set_comment(round_id, evaluator, code, st.session_state[key])
    except (OSError, ValueError, store.StoreError) as exc:
        st.session_state[f"{key}|error"] = str(exc)
    else:
        st.session_state.pop(f"{key}|error", None)


def _guide(level):
    with st.expander(f"What the ratings mean for {LEVELS[level]}"):
        st.caption("4 is between 5 and 3. 2 is between 3 and 1.")
        st.table(
            pd.DataFrame(
                [(c.name, c.five, c.three, c.one) for c in CRITERIA[level]],
                columns=["Criterion", "5", "3", "1"],
            ).set_index("Criterion")
        )


# --- results -------------------------------------------------------------


def choose_round(current):
    saved = {r["id"]: r for r in rounds.all_saved()}
    saved.setdefault(current["id"], current)
    ids = sorted(saved, key=lambda i: saved[i]["created_at"], reverse=True)
    chosen = remembered(
        "Round", ids, "results_round",
        format_func=lambda i: saved[i]["name"]
        + (" (closed)" if saved[i]["closed_at"] else ""),
    )
    return saved[chosen]


def _progress_note(document, people, results):
    complete = sum(r.evaluators > 0 and r.done == r.evaluators for r in results.values())
    st.caption(
        f"{complete} of {len(people)} employees have been scored by all their evaluators."
    )
    if document["managed"]:
        st.warning(
            "This PC only has the ratings given on it. HR combines them with the other "
            "evaluators' to get the final results."
        )


def _results_view(current):
    left, right = st.columns(2)
    with left:
        document = choose_round(current)
    people, without = rounds.split_by_criteria(rounds.people(document))
    if not people:
        st.info("This round has no employees to show.")
        return
    with right:
        department = remembered(
            "Department", sorted({p["department"] for p in people}), "results_department"
        )

    results = {p["code"]: summary.combined(document, p) for p in people}
    _progress_note(document, people, results)

    shown = [p for p in people if p["department"] == department]
    for level, group in _by_level(shown):
        st.subheader(f"{LEVELS[level]} ({len(group)})")
        _results_table(document, level, group, results)
        _comments(document, level, group)
    if any(results[p["code"]].to_discuss for p in shown):
        st.caption(
            "Orange: evaluators gave ratings 2 or more apart. Worth discussing together."
        )

    _printouts(document, department, shown, results)
    _details(document, shown)
    unscored = [p for p in without if p["department"] == department]
    if unscored:
        st.caption(
            "Not evaluated, because their level has no criteria: "
            + ", ".join(f"{p['name']} ({p['level'] or 'no level'})" for p in unscored)
        )


def _results_table(document, level, group, results):
    labels = _people_columns(group)
    weights = document["weights"][level]
    rows, styles = [], []
    for criterion in CRITERIA[level]:
        row = {"Criterion": criterion.name, "Weight": f"{weights[criterion.id]:g}%"}
        style = {}
        for code in labels:
            value = results[code].by_criterion.get(criterion.id)
            row[code] = "–" if value is None else f"{value:g}"
            if criterion.id in results[code].to_discuss:
                style[code] = MARK_STYLE
        rows.append(row)
        styles.append(style)
    final, letters, done = ({"Criterion": n, "Weight": ""} for n in (
        "Final score", "Grade", "Evaluators done"
    ))
    for code in labels:
        result = results[code]
        final[code] = "–" if result.score is None else f"{result.score:.2f}"
        letters[code] = "–" if result.score is None else grade(result.score)[0]
        done[code] = (
            f"{result.done} of {result.evaluators}" if result.evaluators else "none assigned"
        )
    bold = dict.fromkeys(["Criterion", *labels], "font-weight: bold")
    rows += [final, letters, done]
    styles += [bold, bold, {}]

    table = pd.DataFrame(rows, columns=["Criterion", "Weight", *labels])
    style = pd.DataFrame(styles, columns=table.columns, dtype="object").fillna("")
    st.dataframe(
        table.style.apply(lambda _: style, axis=None),
        hide_index=True,
        width="content",
        height=38 + 35 * len(table),
        column_config={
            "Criterion": st.column_config.TextColumn(width=CRITERION_WIDTH, pinned=True),
            "Weight": st.column_config.TextColumn(width=WEIGHT_WIDTH, pinned=True),
            **{
                code: st.column_config.TextColumn(
                    label, width=PERSON_WIDTH, alignment="right"
                )
                for code, label in labels.items()
            },
        },
    )


def _comments(document, level, group):
    """Everything the evaluators wrote about these employees."""
    written = [
        (label, [
            (document["evaluators"].get(eid, "?"), rounds.comment_of(document, eid, code))
            for eid, _ in document["assignments"].get(code, [])
            if rounds.comment_of(document, eid, code)
        ])
        for code, label in _people_columns(group).items()
    ]
    count = sum(len(comments) for _, comments in written)
    if not count:
        return
    with st.expander(f"Comments for {LEVELS[level]} ({count})"):
        for label, comments in written:
            if comments:
                st.markdown(f"**{label}**")
            for name, text in comments:
                st.caption(name)
                st.text(text)  # as typed: no markdown


def _printouts(document, department, people, results):
    if document["managed"]:
        return  # only this PC's own ratings, so not the real result
    with st.expander("Print one page per employee"):
        people = [p for _, group in _by_level(people) for p in group]
        ready = {p["code"]: p for p in people if results[p["code"]].score is not None}
        waiting = [p["name"] for p in people if p["code"] not in ready]
        if not ready:
            st.info("No employee here has a score yet.")
            return
        chosen = st.selectbox(
            "Print", [ALL, *ready], key=f"print_{document['id']}_{department}",
            format_func=lambda c: (
                f"Everyone with a score in {department} ({len(ready)})" if c == ALL
                else f"{ready[c]['name']} ({c})"
            ),
        )
        show_evaluators = st.checkbox(
            "Include evaluators' names and their own ratings", key="print_evaluators",
            help="Leave this off if the page will be given to the employee.",
        )
        if waiting:
            st.caption("Not scored yet: " + ", ".join(waiting))
        if not st.button("Create PDF", type="primary"):
            return
        printed = list(ready.values()) if chosen == ALL else [ready[chosen]]
        subject = department if chosen == ALL else f"{chosen} {ready[chosen]['name']}"
        try:
            with st.spinner("Creating the PDF..."):
                page = printout.html(document, printed, results, show_evaluators)
                path = share.save_to_downloads(
                    share.file_name("Evaluation", document, subject, "pdf"),
                    printout.to_pdf(page),
                )
        except (printout.PrintError, OSError) as exc:
            st.error(f"The PDF could not be created: {exc}")
            return
        st.success(f"Saved: `{path}`. It opens by itself, ready to print.")
        printout.open_file(path)


def _details(document, people):
    with st.expander("See each evaluator's ratings for one employee"):
        by_code = {p["code"]: p for p in people}
        code = st.selectbox(
            "Employee", list(by_code), index=None, placeholder="Choose an employee",
            format_func=lambda c: f"{by_code[c]['name']} ({c})", key="results_employee",
        )
        if code not in by_code:
            return
        person = by_code[code]
        assigned = document["assignments"].get(person["code"], [])
        if not assigned:
            st.info("No evaluators are assigned to this employee.")
            return
        level = level_key(person["level"])
        weights = document["weights"][level]
        table = pd.DataFrame({
            "Criterion": [c.name for c in CRITERIA[level]] + ["Score"],
            "Weight": [f"{weights[c.id]:g}%" for c in CRITERIA[level]] + [""],
        })
        config = {"Criterion": st.column_config.TextColumn(width=CRITERION_WIDTH)}
        for eid, share_ in assigned:
            ratings = rounds.ratings_of(document, eid, person["code"])
            result = score(level, ratings, weights)
            table[eid] = [
                str(ratings.get(c.id, "–")) for c in CRITERIA[level]
            ] + [f"{round_score(result.exact):.2f}" if result.done else "–"]
            config[eid] = st.column_config.TextColumn(
                f"{document['evaluators'].get(eid, '?')} ({share_:g}%)", alignment="right"
            )
        st.dataframe(table, hide_index=True, width="content", column_config=config,
                     height=38 + 35 * len(table))


# --- summary -------------------------------------------------------------


def _summary_view(current):
    document = choose_round(current)
    people, without = rounds.split_by_criteria(rounds.people(document))
    if not people:
        st.info("This round has no employees to show.")
        return
    results = {p["code"]: summary.combined(document, p) for p in people}
    _progress_note(document, people, results)

    st.subheader(f"Everyone ({len(people)})")
    rows = summary.everyone(people, results)
    counts = summary.grade_counts(rows)
    meanings = {letter: meaning for _, letter, meaning in GRADES}
    for column, (letter, count) in zip(st.columns(len(counts)), counts.items()):
        column.metric(
            f"Grade {letter}" if letter in meanings else letter, count,
            help=meanings.get(letter),
        )
    st.dataframe(
        pd.DataFrame(rows).astype({"Final score": "float64"}),
        hide_index=True, width="stretch", placeholder="–",
        height=38 + 35 * len(rows),
        column_config={"Final score": st.column_config.NumberColumn(format="%.2f")},
    )
    if any(0 < r.done < r.evaluators for r in results.values()):
        st.caption(
            "Where not all evaluators are done, the score can still change."
        )
    if without:
        st.caption(
            "Not evaluated, because their level has no criteria: "
            + ", ".join(f"{p['name']} ({p['level'] or 'no level'})" for p in without)
        )

    compared = summary.evaluators(document, people)
    if len(compared) < 2:
        return
    st.subheader("Evaluators")
    numbers = ["Average score", "Lowest", "Highest", "Compared with others"]
    st.dataframe(
        pd.DataFrame(compared).astype(dict.fromkeys(numbers, "float64")),
        hide_index=True, width="stretch", placeholder="–",
        column_config={
            **{n: st.column_config.NumberColumn(format="%.2f") for n in numbers[:3]},
            "Compared with others": st.column_config.NumberColumn(format="%+.2f"),
        },
    )
    st.caption(
        "Averages can differ simply because evaluators score different people. "
        "\"Compared with others\" only uses employees that another evaluator has also "
        "finished: +0.50 means this evaluator gave the same people half a point more, "
        "on average, than the others did."
    )


# --- share files ---------------------------------------------------------


def _share_view(document):
    if document["managed"]:
        _send_scores(document)
        st.divider()
        _open_setup("Open an updated setup file")
        return
    if rounds.has_content(document):
        _send_setup(document)
        st.divider()
        _import_scores(document)
        st.divider()
        st.caption(
            "Did HR send you a setup file? It can't be opened while this PC has a setup of "
            "its own. If that was only a test, open Config and use \"Clear this setup\" first."
        )
        return
    _open_setup("Open a setup file from HR")
    st.caption(
        "Are you HR? Add the evaluators on the Config page first. You can then create "
        "their setup files here."
    )


def _save_files(files):
    try:
        paths = [share.save_to_downloads(name, data) for name, data in files]
    except OSError as exc:
        st.error(f"Could not save the file: {exc}")
        return
    st.success("Saved:\n\n" + "\n\n".join(f"`{path}`" for path in paths))


def _send_setup(document):
    st.subheader("1. Send setup files to the evaluators")
    st.write(
        "Each evaluator gets their own file. It holds only the people they score, with "
        "their department, level, years of service and leave days. Anyone who has the file can read it, "
        "so send it privately."
    )
    people, _ = rounds.split_by_criteria(rounds.people(document))
    codes = {p["code"] for p in people}
    options = [
        eid for eid in document["evaluators"] if rounds.assigned_to(document, eid) & codes
    ]
    if not options:
        st.info("Choose who evaluates each employee on the Config page first.")
        return
    chosen = st.multiselect(
        "Evaluators", options, default=options, format_func=document["evaluators"].get
    )
    if st.button("Create setup files", type="primary", disabled=not chosen):
        _save_files([share.setup_file(document, eid) for eid in chosen])


def _import_scores(document):
    st.subheader("2. Import the score files they send back")
    version = st.session_state.get("import_version", 0)
    uploads = st.file_uploader(
        "Score files", type=["json"], accept_multiple_files=True, key=f"import_{version}"
    )
    ready = {}
    for upload in uploads or []:
        try:
            checked = share.read_scores(upload.getvalue(), document)
        except share.ShareError as exc:
            st.error(f"{upload.name}: {exc}")
            continue
        if checked["evaluator"] in ready:
            st.error(
                f"{upload.name}: there are two files from {checked['name']}. "
                "Please keep only the newest one."
            )
            return
        ready[checked["evaluator"]] = checked
        st.write(
            f"**{checked['name']}**: finished {checked['finished']} of "
            f"{checked['people']} employees"
        )
        if checked["not_assigned"]:
            st.warning(
                "Left out, because these employees are no longer assigned to "
                f"{checked['name']}: " + ", ".join(checked["not_assigned"])
            )
    if not ready:
        return
    replaced = [c["name"] for c in ready.values() if c["replaces"]]
    sure = not replaced or st.checkbox(
        f"Replace the different ratings or comments already saved here for {', '.join(replaced)}"
    )
    if st.button("Import scores", type="primary", disabled=not sure):
        try:
            for checked in ready.values():
                share.import_scores(checked)
        except OSError as exc:
            st.error(f"Could not save: {exc}")
            return
        st.session_state["import_version"] = version + 1
        st.session_state[NOTE] = (
            "Imported scores from " + ", ".join(c["name"] for c in ready.values())
        )
        st.rerun()


def _send_scores(document):
    st.subheader("Send your scores to HR")
    people, _ = rounds.split_by_criteria(rounds.people(document))
    for evaluator, name in document["evaluators"].items():
        codes = rounds.assigned_to(document, evaluator)
        mine = [p for p in people if p["code"] in codes]
        if not mine:
            continue
        finished = sum(
            score(
                level_key(p["level"]),
                rounds.ratings_of(document, evaluator, p["code"]),
                document["weights"][level_key(p["level"])],
            ).done
            for p in mine
        )
        st.write(f"**{name}**: finished {finished} of {len(mine)} employees")
        if finished < len(mine):
            st.caption("You can send it now and again later. HR only counts finished employees.")
        if st.button(f"Create score file for {name}", key=f"send_{evaluator}", type="primary"):
            _save_files([share.score_file(document, evaluator)])


def _open_setup(title):
    st.subheader(title)
    version = st.session_state.get("setup_version", 0)
    upload = st.file_uploader("Setup file", type=["json"], key=f"setup_{version}")
    if upload is None:
        return
    try:
        content = share.open_setup(upload.getvalue())
    except share.ShareError as exc:
        st.error(str(exc))
        return
    except OSError as exc:
        st.error(f"Could not save: {exc}")
        return
    st.session_state["setup_version"] = version + 1
    st.session_state[NOTE] = (
        f"Ready: round {content['round_name']}, {len(content['people'])} employees for "
        f"{content['evaluator_name']} to score. Choose Score above to start."
    )
    st.rerun()
