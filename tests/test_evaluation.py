import io
import json
import os
import pathlib
import sys

import openpyxl
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from make_files import APPROVED, employee, employee_xlsx, leave_xlsx  # noqa: E402
from trend_review import (  # noqa: E402
    loader, page_config, page_evaluation, page_pay, pay, printout, rounds, scoring, share, store, summary,
)
from trend_review.criteria import CRITERIA, default_weights, level_key  # noqa: E402

STAFF = [c.id for c in CRITERIA["staff"]]
WEIGHTS = default_weights()


@pytest.fixture(autouse=True)
def pc(tmp_path, monkeypatch):
    """pc("name") switches to another computer's data folder."""
    def switch(name):
        monkeypatch.setenv("TREND_PERFORMANCE_REVIEW_DATA", str(tmp_path / name))
        downloads = tmp_path / f"{name}-downloads"
        downloads.mkdir(exist_ok=True)
        monkeypatch.setenv("TREND_PERFORMANCE_REVIEW_DOWNLOADS", str(downloads))
    switch("hr")
    return switch


def upload_people(*people):
    store.save("employees", loader.load_employees(employee_xlsx(people)), "e.xlsx")


def ready_round(assignments=None):
    """Three staff, evaluators Ann and Bob, saved as the open round."""
    upload_people(
        employee("S1", "Som"), employee("S2", "Suda"), employee("S3", "Mana"),
        employee("T1", "Boss", level="TOP Management"), employee("N1", "Nolevel", level=None),
    )
    document = rounds.blank("2026")
    document["evaluators"] = {"a": "Ann", "b": "Bob", "c": "Cat"}
    document["assignments"] = assignments or {
        "S1": [["a", 60], ["b", 40]], "S2": [["a", 50], ["b", 30], ["c", 20]],
    }
    rounds.save(document)
    return document


def rate(evaluator, code, values, level="staff"):
    values = [values] * 10 if isinstance(values, int) else values
    ids = [c.id for c in CRITERIA[level]]
    rounds.set_ratings(
        rounds.current()["id"], evaluator, [(code, cid, v) for cid, v in zip(ids, values)]
    )


# --- criteria ---


def test_default_weights_total_100():
    assert all(sum(group.values()) == 100 and len(group) == 10 for group in WEIGHTS.values())


def test_criteria_match_the_excel_file():
    path = ROOT / "Evaluataion Criteria.xlsx"
    if not path.exists():
        pytest.skip("criteria file not on this PC")
    sheet = openpyxl.load_workbook(path).worksheets[0]
    for top, level in ((6, "manager"), (21, "senior_staff"), (36, "staff"), (51, "operation")):
        for row, c in enumerate(CRITERIA[level], start=top):
            values = [sheet.cell(row, column).value for column in range(1, 7)]
            assert values[2] * 100 == pytest.approx(c.weight)
            assert [v for i, v in enumerate(values) if i != 2] == [
                c.name, c.category, c.five, c.three, c.one
            ]


@pytest.mark.parametrize("text, key", [
    ("Manager", "manager"), ("senior staff", "senior_staff"), (" Staff ", "staff"),
    ("Operation", "operation"), ("TOP Management", None), ("", None),
])
def test_levels(text, key):
    assert level_key(text) == key


# --- scoring ---


def test_score_by_hand():
    # Staff weights: 20 15 10 10 5 10 10 10 5 5
    values = [5, 4, 3, 3, 2, 4, 5, 1, 3, 4]
    # 1.00 + .60 + .30 + .30 + .10 + .40 + .50 + .10 + .15 + .20
    result = scoring.score("staff", dict(zip(STAFF, values)), WEIGHTS["staff"])
    assert scoring.round_score(result.exact) == 3.65


def test_score_needs_every_criterion():
    ratings = dict.fromkeys(STAFF[:9], 5)
    result = scoring.score("staff", ratings, WEIGHTS["staff"])
    assert (result.rated, result.needed, result.exact) == (9, 10, None)


def test_zero_weight_criterion_need_not_be_rated():
    weights = {**WEIGHTS["staff"], "staff.9": 0, "staff.10": 10}
    ratings = {cid: 4 for cid in STAFF if cid != "staff.9"}
    result = scoring.score("staff", ratings, weights)
    assert result.done and scoring.round_score(result.exact) == 4


@pytest.mark.parametrize("exact, rounded, letter", [
    (5, 5, "A"), (4.5, 4.5, "A"), (4.495, 4.5, "A"), (4.4949, 4.49, "B"), (3.5, 3.5, "B"),
    (3.49, 3.49, "C"), (2.5, 2.5, "C"), (2.49, 2.49, "D"), (1.5, 1.5, "D"), (1.49, 1.49, "E"),
    (1, 1, "E"),
])
def test_grades(exact, rounded, letter):
    assert scoring.round_score(exact) == rounded
    assert scoring.grade(rounded)[0] == letter


def test_combining_evaluators():
    def all_(value):
        return dict.fromkeys(STAFF, value)

    def run(assigned, ratings):
        return scoring.combine("staff", assigned, ratings, WEIGHTS["staff"])

    two = run([["a", 60], ["b", 40]], {"a": all_(5), "b": all_(4)})
    assert (two.score, two.done, two.evaluators, two.to_discuss) == (4.6, 2, 2, set())

    three = run([["a", 50], ["b", 30], ["c", 20]], {"a": all_(5), "b": all_(4), "c": all_(2)})
    assert three.score == 4.1  # 2.5 + 1.2 + .4
    assert three.to_discuss == set(STAFF)

    # Cat unfinished: Ann and Bob's 50/30 stretch to fill 100%.
    partial = run([["a", 50], ["b", 30], ["c", 20]],
                  {"a": all_(5), "b": all_(1), "c": {"staff.1": 1}})
    assert (partial.done, partial.score) == (2, 3.5)

    none = run([["a", 100]], {})
    assert (none.done, none.score, none.by_criterion) == (0, None, {})


def test_only_the_criteria_that_differ_by_two_are_flagged():
    a = dict.fromkeys(STAFF, 3)
    b = {**a, "staff.2": 5, "staff.3": 4}
    result = scoring.combine("staff", [["a", 50], ["b", 50]], {"a": a, "b": b}, WEIGHTS["staff"])
    assert result.to_discuss == {"staff.2"}
    assert result.by_criterion["staff.2"] == 4


@pytest.mark.parametrize("value", [0, 6, 2.5, "x", None, float("nan"), ""])
def test_invalid_ratings(value):
    assert scoring.as_rating(value) is None


def test_typed_ratings():
    def typed(edits, seen):
        return page_evaluation.typed_ratings(edits, seen, STAFF)

    seen = {0: {"S1": 1}, 1: {"S2": 2}}
    assert typed(seen, seen) == []
    assert typed({0: {"S1": 1, "S2": 3}, 1: {"S2": None}, 2: {"S1": 7}}, seen) == [
        ("S2", "staff.1", 3), ("S2", "staff.2", None), ("S1", "staff.3", None),
    ]
    # The browser forgot its edits: nothing was cleared, only the new one counts.
    assert typed({}, seen) == []
    assert typed({4: {"S1": 5}}, seen) == [("S1", "staff.5", 5)]
    assert typed({0: {"S1": 4}}, seen) == [("S1", "staff.1", 4)]


def test_saving_typed_ratings(monkeypatch):
    document = ready_round()
    state = {}
    monkeypatch.setattr(page_evaluation.st, "session_state", state)

    def edit(edits):
        state["k"] = {"edited_rows": edits}
        page_evaluation._save_ratings(document["id"], "a", STAFF, "k")
        return rounds.ratings_of(rounds.current(), "a", "S1")

    assert edit({0: {"S1": 3}}) == {"staff.1": 3}
    assert edit({0: {"S1": 3}, 1: {"S1": 4}}) == {"staff.1": 3, "staff.2": 4}
    assert edit({0: {"S1": 3}, 1: {"S1": None}}) == {"staff.1": 3}
    edit({0: {"S1": 3}, 1: {"S1": 4}})
    assert edit({}) == {"staff.1": 3, "staff.2": 4}  # forgotten by the browser
    assert edit({4: {"S1": 2}}) == {"staff.1": 3, "staff.2": 4, "staff.5": 2}

    monkeypatch.setattr(rounds, "save", lambda _: (_ for _ in ()).throw(OSError("disk full")))
    assert "staff.6" not in edit({4: {"S1": 2}, 5: {"S1": 1}})
    assert state["k_error"] == "disk full"


def test_invalid_ratings_are_reported():
    table = pd.DataFrame({"S1": pd.array([1, None, 7], dtype="Int64")}, index=STAFF[:3])
    assert page_evaluation.invalid_ratings(table, ["S1"]) == [("S1", "staff.3", 7)]


# --- rounds ---


def test_opening_the_app_saves_nothing():
    rounds.current()
    assert rounds.all_saved() == []


def test_ratings_survive_new_uploads_and_clear():
    ready_round()
    rate("a", "S1", 4)
    rate("b", "S1", 3)
    upload_people(employee("S1", "Som"), employee("S9", "New"))
    document = rounds.current()
    assert rounds.ratings_of(document, "a", "S1") == dict.fromkeys(STAFF, 4)
    assert rounds.ratings_of(document, "b", "S1") == dict.fromkeys(STAFF, 3)
    rounds.set_ratings(document["id"], "a", [("S1", "staff.1", None), ("S1", "staff.2", 9)])
    left = rounds.ratings_of(rounds.current(), "a", "S1")
    assert "staff.1" not in left and "staff.2" not in left and len(left) == 8


def test_level_change_keeps_the_old_ratings():
    ready_round()
    rate("a", "S1", 4)
    upload_people(employee("S1", "Som", level="Senior Staff"))
    ratings = rounds.ratings_of(rounds.current(), "a", "S1")
    assert scoring.score("senior_staff", ratings, WEIGHTS["senior_staff"]).rated == 0
    assert scoring.score("staff", ratings, WEIGHTS["staff"]).done


def test_old_round_is_frozen():
    ready_round()
    rate("a", "S1", 4)
    old_id = rounds.current()["id"]
    rounds.start_new("2027")

    new = rounds.current()
    assert (new["name"], new["ratings"]) == ("2027", {})
    assert new["evaluators"] == {"a": "Ann", "b": "Bob", "c": "Cat"}
    new["weights"]["staff"]["staff.1"] = 1
    rounds.save(new)
    upload_people(employee("S2", "Suda"))  # S1 has left

    old = next(r for r in rounds.all_saved() if r["id"] == old_id)
    assert old["closed_at"] and old["weights"]["staff"]["staff.1"] == 20
    assert {"S1", "S2", "S3"} <= {p["code"] for p in rounds.people(old)}
    assert rounds.ratings_of(old, "a", "S1")
    with pytest.raises(ValueError, match="no longer open"):
        rounds.set_ratings(old_id, "a", [("S1", "staff.1", 1)])


def test_damaged_round_is_not_ignored():
    document = ready_round()
    path = pathlib.Path(store.data_dir(), "rounds", f"{document['id']}.json")
    path.write_text("{oops")
    with pytest.raises(store.StoreError):
        rounds.current()


def test_evaluator_list_rules():
    ready_round({"S1": [["a", 100]]})
    rate("b", "S1", 3)
    document = rounds.current()
    with pytest.raises(ValueError, match="still assigned"):
        rounds.update_evaluators(document, [("b", "Bob"), ("c", "Cat")])
    with pytest.raises(ValueError, match="already given ratings"):
        rounds.update_evaluators(document, [("a", "Ann")])
    with pytest.raises(ValueError, match="twice"):
        rounds.update_evaluators(document, [("a", "Ann"), ("b", "ann ")])
    rounds.update_evaluators(document, [("a", "Anna"), ("b", "Bob"), (None, "Dan"), (None, None)])
    assert document["evaluators"]["a"] == "Anna"
    assert list(document["evaluators"].values()) == ["Anna", "Bob", "Dan"]


@pytest.mark.parametrize("pairs, problem", [
    ([], None), ([["a", 100]], None), ([["a", 50], ["b", 50]], None),
    ([["a", 33.33], ["b", 33.33], ["c", 33.34]], None),
    ([["a", 50], ["b", 40]], "90%"), ([["a", 50], ["a", 50]], "twice"),
    ([["a", 100], ["b", 0]], "above 0"),
])
def test_assignment_rules(pairs, problem):
    found = rounds.check_assignment(pairs)
    assert found is None if problem is None else problem in found


def test_reading_the_assignment_table():
    def row(code, *cells):
        names = [f"{kind} {slot}" for slot in (1, 2, 3) for kind in ("Evaluator", "%")]
        return {"Employee Code": code, "Name": code, **dict(zip(names, cells))}

    nan = float("nan")
    table = pd.DataFrame([
        row("OK", "Ann", 60.0, "Bob", 40.0, None, nan),
        row("GAP", None, nan, "Bob", 100.0, None, nan),
        row("EMPTY", None, nan, None, nan, None, 0.0),
        row("STRAY", "Ann", 50.0, None, 50.0, None, nan),
        row("SHORT", "Ann", 50.0, "Bob", nan, None, nan),
    ])
    assignments, problems = page_config.read_assignments(table, {"a": "Ann", "b": "Bob"})
    assert assignments == {"OK": [["a", 60], ["b", 40]], "GAP": [["b", 100]]}
    assert [p.split(":")[0] for p in problems] == ["STRAY", "SHORT"]


# --- files between PCs ---


def test_two_pcs_round_trip(pc):
    ready_round()
    store.save("leave", loader.load_leave(
        leave_xlsx([("S1", "ลาป่วย", 1.5, APPROVED), ("S3", "ลาป่วย", 9, APPROVED)])
    ), "l.xlsx")
    rate("b", "S1", 3)
    name, setup = share.setup_file(rounds.current(), "a")
    assert name == "Evaluation setup 2026 - Ann.json"
    text = setup.decode("utf-8")
    assert "S1" in text and "S3" not in text  # only the people Ann scores
    assert "SECRET" not in text and "Bob" not in text

    pc("ann")
    share.open_setup(setup)
    here = rounds.current()
    assert here["managed"] and here["evaluators"] == {"a": "Ann"}
    assert {p["code"]: p["leave"]["Sick Leave"] for p in rounds.people(here)} == {
        "S1": 1.5, "S2": 0}
    assert not os.path.exists(store._path("employees"))
    rate("a", "S1", 5)
    rate("a", "S2", [4] * 9 + [None])
    share.open_setup(setup)  # opening it again keeps the ratings
    _, scores = share.score_file(rounds.current(), "a")

    pc("hr")
    checked = share.read_scores(scores, rounds.current())
    assert (checked["people"], checked["finished"], checked["replaces"]) == (2, 1, False)
    share.import_scores(checked)
    document = rounds.current()
    assert rounds.ratings_of(document, "b", "S1") == dict.fromkeys(STAFF, 3)  # untouched
    person = next(p for p in rounds.people(document) if p["code"] == "S1")
    assert summary.combined(document, person).score == 4.2  # 5 x 60% + 3 x 40%

    assert not share.read_scores(scores, document)["replaces"]  # identical
    rate("a", "S1", 1)
    assert share.read_scores(scores, rounds.current())["replaces"]


def test_two_evaluators_sharing_one_pc(pc):
    ready_round({"S1": [["a", 50], ["b", 50]], "S2": [["b", 100]]})
    document = rounds.current()
    setups = [share.setup_file(document, eid)[1] for eid in ("a", "b")]
    document["assignments"] = {"S3": [["a", 100]]}
    moved = share.setup_file(document, "a")[1]

    pc("shared")
    for setup in setups:
        share.open_setup(setup)
    here = rounds.current()
    assert rounds.assigned_to(here, "a") == {"S1"}
    assert rounds.assigned_to(here, "b") == {"S1", "S2"}
    share.open_setup(moved)
    here = rounds.current()
    assert rounds.assigned_to(here, "a") == {"S3"}
    assert rounds.assigned_to(here, "b") == {"S1", "S2"}
    assert {p["code"] for p in rounds.people(here)} == {"S1", "S2", "S3"}


def test_next_round_on_an_evaluators_pc(pc):
    ready_round()
    first = share.setup_file(rounds.current(), "a")[1]
    rate("b", "S1", 3)
    rounds.start_new("2027")
    second = share.setup_file(rounds.current(), "a")[1]
    pc("ann")
    share.open_setup(first)
    rate("a", "S1", 5)
    scores = share.score_file(rounds.current(), "a")[1]
    share.open_setup(second)
    assert [r["name"] for r in rounds.all_saved()] == ["2027", "2026"]
    with pytest.raises(share.ShareError, match="already been closed"):
        share.open_setup(first)
    pc("hr")
    with pytest.raises(share.ShareError, match="for round 2026"):
        share.read_scores(scores, rounds.current())


def test_bad_files_are_refused(pc):
    ready_round()
    rate("a", "S1", 5)
    document = rounds.current()
    setup, scores = share.setup_file(document, "a")[1], share.score_file(document, "a")[1]
    with pytest.raises(share.ShareError, match="already holds its own"):
        share.open_setup(setup)
    with pytest.raises(share.ShareError, match="score file is needed"):
        share.read_scores(setup, document)
    for junk in (b"hello", b"[]", b"\xff\xfe\x00", b"{}"):
        with pytest.raises(share.ShareError, match="not a file made by"):
            share.read_scores(junk, document)

    broken = json.loads(scores)
    broken["ratings"]["S1"]["staff.1"] = 7
    with pytest.raises(share.ShareError, match="damaged"):
        share.read_scores(json.dumps(broken).encode(), document)
    extra = json.loads(scores)
    extra["ratings"]["S3"] = {"staff.1": 5}
    checked = share.read_scores(json.dumps(extra).encode(), document)
    assert checked["not_assigned"] == ["S3"] and "S3" not in checked["ratings"]

    pc("ann")
    with pytest.raises(share.ShareError, match="setup file is needed"):
        share.open_setup(scores)
    evil = json.loads(setup)
    evil["round_id"] = "../../evil"
    with pytest.raises(share.ShareError, match="damaged"):
        share.open_setup(json.dumps(evil).encode())


def test_downloads_never_overwrite():
    first = share.save_to_downloads("a.json", b"1")
    second = share.save_to_downloads("a.json", b"2")
    assert os.path.basename(second) == "a (2).json"
    assert pathlib.Path(first).read_bytes() == b"1"


# --- pages ---


def open_page(name, view=None, function="render"):
    app = AppTest.from_string(
        f"import sys; sys.path.insert(0, {str(ROOT)!r})\n"
        f"from trend_review import {name}\n{name}.{function}()",
        default_timeout=30,
    )
    if view:
        app.session_state["evaluation_view"] = view
    app.run()
    assert not app.exception, app.exception
    return app


def text_of(app):
    return " ".join(e.value for kind in ("info", "caption", "warning", "markdown", "error")
                    for e in getattr(app, kind))


def test_pages_before_any_setup():
    assert "Upload the employee file" in text_of(open_page("page_evaluation"))
    open_page("page_evaluation", "Results")
    open_page("page_evaluation", "Share files")
    assert "Upload the employee file" in text_of(open_page("page_config"))
    upload_people(employee("S1"))
    assert "Config page first" in text_of(open_page("page_evaluation"))


def test_results_page():
    ready_round()
    rate("a", "S1", 5)
    rate("b", "S1", 3)
    rate("a", "S2", 4)
    app = open_page("page_evaluation", "Results")
    table = app.dataframe[0].value.set_index("Criterion")
    assert table.loc["Final score"].tolist()[1:] == ["4.20", "4.00", "–"]
    assert table.loc["Grade"].tolist()[1:] == ["B", "B", "–"]
    assert table.loc["Evaluators done"].tolist()[1:] == ["2 of 2", "1 of 3", "none assigned"]
    assert "1 of 3 employees have been scored" in text_of(app)
    assert "Boss Jaidee (TOP Management)" in text_of(app)
    assert "Nolevel Jaidee (no level)" in text_of(app)
    assert "Orange" in text_of(app)


def test_score_and_share_and_config_pages_draw():
    ready_round()
    rate("a", "S1", 5)
    app = open_page("page_evaluation")
    summary = app.dataframe[-1].value.set_index("")
    assert summary.loc["Score"].tolist() == ["5.00", "–"]
    assert summary.loc["Criteria rated"].tolist() == ["10 of 10", "0 of 10"]
    assert "finished 1 of 2" in text_of(app)

    app = open_page("page_evaluation", "Share files")
    next(b for b in app.button if b.label == "Create setup files").click().run()
    assert not app.exception
    assert len(os.listdir(os.environ["TREND_PERFORMANCE_REVIEW_DOWNLOADS"])) == 3
    assert "Employees without an evaluator: 1" in text_of(open_page("page_config"))


def test_config_is_view_only_on_an_evaluators_pc(pc):
    ready_round()
    setup = share.setup_file(rounds.current(), "a")[1]
    pc("ann")
    share.open_setup(setup)
    app = open_page("page_config")
    assert "view-only" in text_of(app)
    assert [b.label for b in app.button] == ["Stop using HR's setup"]
    assert "finished 0 of 2" in text_of(open_page("page_evaluation", "Share files"))


def test_start_new_round_from_config():
    ready_round()
    rate("a", "S1", 5)
    app = open_page("page_config")
    new_name = next(t for t in app.text_input if t.label == "Name of the new round")
    new_name.input("2027")
    button = next(b for b in app.button if b.label == "Start new round")
    button.click().run()
    assert "tick the box" in text_of(app)
    app.checkbox[0].check()
    next(b for b in app.button if b.label == "Start new round").click().run()
    assert not app.exception
    assert rounds.current()["name"] == "2027"


def test_details_show_each_evaluators_ratings():
    ready_round()
    rate("a", "S1", 5)
    rate("b", "S1", 3)
    app = open_page("page_evaluation", "Results")
    app.selectbox(key="results_employee").select("S1").run()
    assert not app.exception
    table = app.dataframe[-1].value
    assert table["a"].tolist() == ["5"] * 10 + ["5.00"]
    assert table["b"].tolist() == ["3"] * 10 + ["3.00"]


def test_files_through_the_pages(pc):
    ready_round()
    rate("a", "S1", 1)
    setup = share.setup_file(rounds.current(), "a")[1]

    pc("ann")
    app = open_page("page_evaluation", "Share files")
    app.file_uploader[0].upload("setup.json", setup, "application/json").run()
    assert not app.exception and "Ready: round 2026, 2 employees" in app.success[0].value
    rate("a", "S1", 5)
    app = open_page("page_evaluation", "Share files")
    app.button[0].click().run()
    folder = pathlib.Path(os.environ["TREND_PERFORMANCE_REVIEW_DOWNLOADS"])
    scores = next(folder.iterdir()).read_bytes()

    pc("hr")
    app = open_page("page_evaluation", "Share files")
    app.file_uploader[0].upload("scores.json", scores, "application/json").run()
    button = next(b for b in app.button if b.label == "Import scores")
    assert button.disabled  # Ann's 1s on this PC would be replaced
    app.checkbox[0].check().run()
    next(b for b in app.button if b.label == "Import scores").click().run()
    assert not app.exception and "Imported scores from Ann" in app.success[0].value
    assert rounds.ratings_of(rounds.current(), "a", "S1") == dict.fromkeys(STAFF, 5)


def test_add_an_evaluator_from_config():
    upload_people(employee("S1", "Som"))
    app = open_page("page_config")
    box = next(b for b in app.selectbox if b.label == "Add an evaluator")
    box.select("Som Jaidee")
    next(b for b in app.button if b.label == "Add").click().run()
    assert not app.exception
    assert list(rounds.current()["evaluators"].values()) == ["Som Jaidee"]


def test_everyone_who_cannot_be_removed_is_named():
    ready_round({"S1": [["c", 100]]})
    rate("a", "S1", 3)
    document = rounds.current()
    rounds.set_comment(document["id"], "b", "S1", "Good")
    document = rounds.current()
    with pytest.raises(ValueError) as refused:
        rounds.update_evaluators(document, [])
    assert str(refused.value).split("\n\n") == [
        "Ann has already given ratings and can't be removed.",
        "Bob has already written comments and can't be removed.",
        "Cat is still assigned to employees. Take them out of the table below and click "
        "Save evaluators first.",
    ]
    assert len(document["evaluators"]) == 3


def test_refused_names_are_explained_next_to_the_button():
    document = ready_round()
    document["evaluators"]["a"] = "som jaidee"
    rounds.save(document)
    app = open_page("page_config")
    next(b for b in app.selectbox if b.label == "Add an evaluator").select("Som Jaidee")
    next(b for b in app.button if b.label == "Add").click().run()
    assert not app.exception
    assert [e.value for e in app.error] == [
        "Nothing was saved.\n\nSom Jaidee is in the list twice."
    ]
    order = [
        e.label if e.type == "button" else str(getattr(e, "value", "")) for e in app.main
    ]
    message = next(i for i, v in enumerate(order) if v.startswith("Nothing was saved"))
    assert order.index("Save names") < message < order.index("**2. Who scores each employee**")
    assert len(rounds.current()["evaluators"]) == 3
    assert not app.run().error  # gone once the user goes on


# --- clearing a test setup ---


def test_clearing_a_round_keeps_the_settings_and_a_backup():
    ready_round()
    rate("a", "S1", 5)
    document = rounds.current()
    rounds.set_comment(document["id"], "a", "S1", "Good")
    rounds.set_adjustments(document["id"], "adjustments", {"S1": 100})
    document = rounds.current()
    document["bonus_months"]["A"] = 4
    document["increase_percent"]["A"] = 9
    document["weights"]["staff"]["staff.1"] = 0
    rounds.save(document)

    backup = rounds.clear(document)
    cleared = rounds.current()
    assert not rounds.has_content(cleared) and cleared["id"] != document["id"]
    for key in ("assignments", "comments", "adjustments", "increase_adjustments"):
        assert cleared[key] == {}
    for key in ("name", "weights", "bonus_months", "increase_percent"):
        assert cleared[key] == document[key]
    assert [r["id"] for r in rounds.all_saved()] == [cleared["id"]]
    assert store.read_json(backup) == document
    assert store.load("employees")["records"]

    # Restoring it by hand, as the README says.
    folder = pathlib.Path(store.data_dir(), "rounds")
    (folder / f"{cleared['id']}.json").unlink()
    pathlib.Path(backup).rename(folder / pathlib.Path(backup).name)
    assert rounds.current() == document


def test_clearing_leaves_closed_rounds_alone():
    ready_round()
    rate("a", "S1", 5)
    rounds.start_new("2027")  # copies the evaluators
    closed = rounds.all_saved()[1]
    rounds.clear(rounds.current())
    assert rounds.all_saved()[1] == closed
    assert rounds.current()["name"] == "2027"
    assert not rounds.has_content(rounds.current())


def test_failing_to_clear_loses_nothing(monkeypatch):
    document = ready_round()

    def full(_):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(rounds, "save", full)
        with pytest.raises(OSError):
            rounds.clear(document)
    assert rounds.current() == document


def test_clear_a_test_setup_and_open_the_file_from_hr(pc):
    ready_round()
    setup = share.setup_file(rounds.current(), "a")
    pc("ann")  # tried things out on her own PC first
    ready_round()
    rate("a", "S1", 1)
    with pytest.raises(share.ShareError, match="already holds its own"):
        share.open_setup(setup[1])
    assert "Clear this setup" in text_of(open_page("page_evaluation", "Share files"))

    app = open_page("page_config")
    next(b for b in app.button if b.label == "Clear this setup").click().run()
    assert "tick the box" in text_of(app) and rounds.has_content(rounds.current())
    next(c for c in app.checkbox if c.label.startswith("Clear the setup")).check()
    next(b for b in app.button if b.label == "Clear this setup").click().run()
    assert not app.exception and not app.error
    assert "The setup is cleared" in app.success[0].value
    assert "Clear this setup" not in [b.label for b in app.button]  # nothing left to clear

    app = open_page("page_evaluation", "Share files")
    app.file_uploader[0].upload(*setup, "application/json").run()
    assert not app.exception and not app.error
    document = rounds.current()
    assert document["managed"] and list(document["evaluators"].values()) == ["Ann"]
    assert not any(document["ratings"].values())
    assert "Clear this setup" not in [b.label for b in open_page("page_config").button]


def test_an_evaluators_pc_can_stop_using_hrs_setup(pc):
    document = ready_round()
    document["weights"]["staff"] |= {"staff.1": 0, "staff.2": WEIGHTS["staff"]["staff.1"]
                                     + WEIGHTS["staff"]["staff.2"]}
    rounds.save(document)
    setup = share.setup_file(document, "a")[1]
    pc("ann")
    share.open_setup(setup)
    rate("a", "S1", 5)
    rounds.set_comment(document["id"], "a", "S1", "Good")
    managed = rounds.current()
    scores = share.score_file(managed, "a")[1]

    label = "Stop using HR's setup"
    app = open_page("page_config")
    assert "employees rated: 1" in text_of(app)
    next(b for b in app.button if b.label == label).click().run()
    assert "tick the box" in text_of(app) and rounds.current() == managed

    app.checkbox[0].check()
    next(b for b in app.button if b.label == label).click().run()
    assert not app.exception and not app.error
    assert "no longer uses HR's setup" in app.success[0].value
    labels = [b.label for b in app.button]
    assert "Save weights" in labels and "Save bonus months" in labels and label not in labels

    own = rounds.current()
    assert not own["managed"] and own["people"] is None and not rounds.has_content(own)
    assert own["weights"] == document["weights"] and own["id"] != document["id"]
    backups = list(pathlib.Path(store.data_dir(), "cleared rounds").glob("*/*.json"))
    assert [store.read_json(b) for b in backups] == [managed]

    # It now works as HR's PC, with a round of its own.
    ready_round()
    with pytest.raises(share.ShareError, match="not for the current round"):
        share.read_scores(scores, rounds.current())
    theirs = share.setup_file(rounds.current(), "b")[1]
    pc("bob")
    share.open_setup(theirs)
    assert rounds.current()["managed"]


def test_empty_rounds_left_by_clearing_are_not_listed(pc):
    ready_round()
    old = share.setup_file(rounds.current(), "a")[1]
    rate("a", "S1", 5)
    rounds.start_new("2027")
    new = share.setup_file(rounds.current(), "a")[1]
    pc("ann")
    ready_round()
    rounds.clear(rounds.current())  # a test setup
    share.open_setup(old)
    rounds.clear(rounds.current())  # "Stop using HR's setup"
    share.open_setup(old)
    rate("a", "S1", 4)
    assert len(rounds.all_saved()) == 3
    for view in ("Results", "Summary"):
        app = open_page("page_evaluation", view)
        chooser = next(s for s in app.selectbox if s.label == "Round")
        assert chooser.options == ["2026"] and chooser.value == rounds.current()["id"]

    share.open_setup(new)  # the next round: the finished one stays in the list
    app = open_page("page_evaluation", "Results")
    chooser = next(s for s in app.selectbox if s.label == "Round")
    assert chooser.options == ["2027", "2026 (closed)"]
    closed = rounds.to_choose_from(rounds.current())[1]
    assert len(rounds.ratings_of(closed, "a", "S1")) == 10


def test_stopping_by_mistake_the_same_setup_file_still_opens(pc):
    setup = share.setup_file(ready_round(), "a")[1]
    pc("ann")
    share.open_setup(setup)
    rounds.clear(rounds.current())
    share.open_setup(setup)
    document = rounds.current()
    assert document["managed"] and [p["code"] for p in document["people"]] == ["S1", "S2"]


# --- comments ---


def comment(evaluator, code, text):
    rounds.set_comment(rounds.current()["id"], evaluator, code, text)


def test_comments_are_kept_per_evaluator_and_round():
    ready_round()
    comment("a", "S1", "  Good KPI\n- on time  ")
    comment("b", "S1", "Needs coaching")
    rate("a", "S1", 4)
    upload_people(employee("S1", "Som"))
    document = rounds.current()
    assert rounds.comment_of(document, "a", "S1") == "Good KPI\n- on time"
    assert rounds.comment_of(document, "b", "S1") == "Needs coaching"
    with pytest.raises(ValueError, match="written comments"):
        rounds.update_evaluators({**document, "assignments": {}, "ratings": {}}, [("a", "Ann")])
    comment("b", "S1", " ")
    assert rounds.current()["comments"]["b"] == {}
    rounds.start_new("2027")
    assert rounds.current()["comments"] == {}
    assert rounds.comment_of(rounds.all_saved()[1], "a", "S1")
    with pytest.raises(ValueError, match="no longer open"):
        rounds.set_comment(document["id"], "a", "S1", "late")


def test_round_saved_before_comments_existed():
    document = ready_round()
    del document["comments"]
    rounds.save(document)
    comment("a", "S1", "Hello")
    assert rounds.comment_of(rounds.current(), "a", "S1") == "Hello"


def test_comments_travel_in_the_score_file(pc):
    ready_round()
    setup = share.setup_file(rounds.current(), "a")[1]
    pc("ann")
    share.open_setup(setup)
    comment("a", "S1", "ดีมาก")
    share.open_setup(setup)  # opening it again keeps the comments
    scores = share.score_file(rounds.current(), "a")[1]

    pc("hr")
    assert "ดีมาก" not in share.setup_file(rounds.current(), "a")[1].decode()
    checked = share.read_scores(scores, rounds.current())
    assert checked["comments"] == {"S1": "ดีมาก"} and not checked["replaces"]
    share.import_scores(checked)
    assert rounds.comment_of(rounds.current(), "a", "S1") == "ดีมาก"
    assert not share.read_scores(scores, rounds.current())["replaces"]

    comment("a", "S1", "Changed here")
    assert share.read_scores(scores, rounds.current())["replaces"]
    older = json.loads(scores)
    del older["comments"]
    checked = share.read_scores(json.dumps(older).encode(), rounds.current())
    assert not checked["replaces"]
    share.import_scores(checked)
    assert rounds.comment_of(rounds.current(), "a", "S1") == "Changed here"

    for bad in ({"S1": 5}, ["S1"]):
        broken = {**older, "comments": bad}
        with pytest.raises(share.ShareError, match="damaged"):
            share.read_scores(json.dumps(broken).encode(), rounds.current())
    stray = {**older, "comments": {"S3": "x"}}
    checked = share.read_scores(json.dumps(stray).encode(), rounds.current())
    assert checked["not_assigned"] == ["S3"] and checked["comments"] == {}


def test_comment_boxes_and_results():
    ready_round()
    comment("b", "S1", "From Bob")
    app = open_page("page_evaluation")
    assert [box.value for box in app.text_area] == ["", ""]  # Ann can't see Bob's
    app.text_area[0].input("# 1. *Strong*").run()
    assert not app.exception
    assert rounds.comment_of(rounds.current(), "a", "S1") == "# 1. *Strong*"
    assert open_page("page_evaluation").text_area[0].value == "# 1. *Strong*"

    app = open_page("page_evaluation", "Results")
    assert [t.value for t in app.text] == ["# 1. *Strong*", "From Bob"]
    assert "Comments for Staff (2)" in [e.label for e in app.expander]


# --- progress and summary ---


def test_missing_criteria():
    ratings = dict.fromkeys(STAFF[:8], 3)
    assert scoring.score("staff", ratings, WEIGHTS["staff"]).missing == ["staff.9", "staff.10"]
    weights = {**WEIGHTS["staff"], "staff.9": 0, "staff.10": 10}
    assert scoring.score("staff", ratings, weights).missing == ["staff.10"]


def test_unfinished_work_is_shown_on_the_score_page():
    ready_round()
    rate("a", "S1", 5)
    rate("a", "S2", [4] * 8 + [None, None])
    app = open_page("page_evaluation")
    box = app.selectbox(key="evaluation_department")
    assert box.options == ["IT (1 of 2 finished)"]
    table = app.dataframe[-1].value.set_index("")
    assert table.loc["Still to rate"].tolist() == ["–", "9, 10"]
    rate("a", "S2", 4)
    app.run()
    assert not app.exception
    assert app.selectbox(key="evaluation_department").options == ["IT (finished)"]


def test_summary_of_everyone():
    document = ready_round()
    rate("a", "S1", 3)
    rate("b", "S1", 3)
    rate("a", "S2", 5)
    people, _ = rounds.split_by_criteria(rounds.people(rounds.current()))
    document = rounds.current()
    rows = summary.everyone(people, {p["code"]: summary.combined(document, p) for p in people})
    assert [(r["Employee Code"], r["Final score"], r["Grade"], r["Evaluators done"])
            for r in rows] == [
        ("S2", 5, "A", "1 of 3"), ("S1", 3, "C", "2 of 2"), ("S3", None, None, "none assigned"),
    ]
    assert summary.grade_counts(rows) == {
        "A": 1, "B": 0, "C": 1, "D": 0, "E": 0, summary.NO_SCORE: 1}


def test_comparing_evaluators():
    ready_round({
        "S1": [["a", 60], ["b", 40]],
        "S2": [["a", 50], ["b", 30], ["c", 20]],
        "S3": [["a", 100]],
    })
    rate("a", "S1", 4)
    rate("b", "S1", 3)
    rate("a", "S2", 5)
    rate("b", "S2", 3)
    rate("a", "S3", 1)
    document = rounds.current()
    people, _ = rounds.split_by_criteria(rounds.people(document))
    ann, bob, cat = summary.evaluators(document, people)
    # Ann's average is close to Bob's only because of S3, whom nobody else scores.
    assert (ann["Finished"], ann["Average score"], ann["Lowest"], ann["Highest"]) == (
        "3 of 3", 3.33, 1, 5)
    assert (ann["Compared with others"], ann["Employees compared"]) == (1.5, 2)
    assert (bob["Average score"], bob["Compared with others"]) == (3, -1.5)
    assert (cat["Finished"], cat["Average score"], cat["Compared with others"]) == (
        "0 of 1", None, None)


def test_summary_page(pc):
    ready_round()
    open_page("page_evaluation", "Summary")  # nothing rated yet
    setup = share.setup_file(rounds.current(), "a")[1]
    rate("a", "S1", 5)
    rate("b", "S1", 3)
    app = open_page("page_evaluation", "Summary")
    assert [m.value for m in app.metric] == ["0", "1", "0", "0", "0", "2"]
    assert app.dataframe[0].value["Name"].tolist()[0] == "Som Jaidee"
    assert app.dataframe[1].value["Evaluator"].tolist() == ["Ann", "Bob", "Cat"]
    assert "Boss Jaidee (TOP Management)" in text_of(app)
    pc("ann")
    open_page("page_evaluation", "Summary")  # no data at all
    share.open_setup(setup)
    app = open_page("page_evaluation", "Summary")
    assert "only has the ratings given on it" in text_of(app)
    assert len(app.dataframe) == 1  # one evaluator: nothing to compare


# --- uploading a new employee file ---


def test_new_employee_file_keeps_the_evaluations():
    ready_round()
    rate("a", "S1", 4)
    rate("a", "S2", 5)
    rounds.set_comment(rounds.current()["id"], "a", "S2", "Very careful")
    before = rounds.current()

    # S1 moved department, S2 is missing, S4 is new.
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.file_uploader[0].upload("new.xlsx", employee_xlsx([
        employee("S1", "Som", department="HR", salary=40000), employee("S4", "New"),
    ]), "application/octet-stream").run()
    assert not app.exception
    assert rounds.current() == before
    document = rounds.current()
    som, new = rounds.people(document)
    assert som["department"] == "HR" and summary.combined(document, som).score == 4
    assert summary.combined(document, new).score is None

    # Back in the file: the ratings and comment are there again.
    upload_people(employee("S2", "Suda"))
    (suda,) = rounds.people(rounds.current())
    assert summary.combined(rounds.current(), suda).score == 5
    assert rounds.comment_of(rounds.current(), "a", "S2") == "Very careful"


def test_salaries_stay_out_of_people_and_shared_files():
    ready_round()
    upload_people(employee("S1", salary=98765), employee("S2", salary=98765))
    rate("a", "S1", 4)
    document = rounds.current()

    def check():
        for _, data in (share.setup_file(document, "a"), share.score_file(document, "a")):
            assert not any(w in data for w in (b"98765", b"salar", b"bonus", b"months", b"adjust", b"increase"))
        assert "98765" not in json.dumps(rounds.people(document))

    check()
    (path,) = pathlib.Path(store.data_dir(), "rounds").iterdir()
    assert "98765" not in path.read_text(encoding="utf-8")  # while the round is open
    rounds.close(document)
    check()
    assert document["salaries"] == {"S1": 98765, "S2": 98765}  # only here


# --- year of service and printouts ---


def test_year_of_service_is_the_last_row_under_the_ratings(pc):
    ready_round()
    _, setup = share.setup_file(rounds.current(), "a")
    table = open_page("page_evaluation").dataframe[-1].value.set_index("")
    assert list(table.index[-2:]) == ["Leave without pay (days)", "Year of Service"]
    assert table.loc["Year of Service"].tolist() == ["2 ปี 3 เดือน"] * 2

    pc("ann")
    old = json.loads(setup)
    for person in old["people"]:
        del person["service"]  # a setup file from an older version
    share.open_setup(json.dumps(old).encode())
    table = open_page("page_evaluation").dataframe[-1].value.set_index("")
    assert table.loc["Year of Service"].tolist() == ["–"] * 2
    share.open_setup(setup)
    table = open_page("page_evaluation").dataframe[-1].value.set_index("")
    assert table.loc["Year of Service"].tolist() == ["2 ปี 3 เดือน"] * 2


def printed(show_evaluators, code="S1"):
    document = rounds.current()
    people = [p for p in rounds.people(document) if p["code"] == code]
    results = {p["code"]: summary.combined(document, p) for p in people}
    return printout.html(document, people, results, show_evaluators)


def test_printout_content():
    ready_round()
    rate("a", "S1", 5)
    rate("b", "S1", 4)
    rounds.set_comment(rounds.current()["id"], "a", "S1", "Good <b>work</b>\n& more")
    page = printed(False)
    assert "Good &lt;b&gt;work&lt;/b&gt;\n&amp; more" in page
    assert "Som Jaidee" in page and "2 ปี 3 เดือน" in page and "ดีเยี่ยม (Outstanding)" in page
    assert "<b>4.60</b>" in page and "Not final" not in page
    assert "Ann" not in page and "Bob" not in page  # may be handed to the employee
    assert "SECRET" not in page and "25000" not in page
    page = printed(True)
    assert "Ann (60%)" in page and "Bob (40%)" in page and "<b>5.00</b>" in page
    rate("a", "S2", 3)
    assert "1 of 3 evaluators have finished" in printed(False, "S2")


def test_printout_from_the_page(pc, monkeypatch):
    made = []
    monkeypatch.setattr(printout, "to_pdf", lambda page: made.append(page) or b"%PDF-made")
    ready_round()
    create = lambda app: next((b for b in app.button if b.label == "Create PDF"), None)
    assert create(open_page("page_evaluation", "Results")) is None  # nobody has a score
    setup = share.setup_file(rounds.current(), "a")[1]
    rate("a", "S1", 5)
    rate("a", "S2", 5)
    app = open_page("page_evaluation", "Results")
    assert "Not scored yet: Mana Jaidee" in text_of(app)
    create(app).click().run()
    assert not app.exception and made[-1].count('class="page"') == 2
    app.selectbox(key=f"print_{rounds.current()['id']}_IT").set_value("S1").run()
    create(app).click().run()
    assert made[-1].count('class="page"') == 1
    folder = pathlib.Path(os.environ["TREND_PERFORMANCE_REVIEW_DOWNLOADS"])
    assert sorted(f.name for f in folder.iterdir()) == [
        "Evaluation 2026 - IT.pdf", "Evaluation 2026 - S1 Som Jaidee.pdf"]

    def fail(page):
        raise printout.PrintError("no Edge")
    monkeypatch.setattr(printout, "to_pdf", fail)
    create(app).click().run()
    assert "no Edge" in app.error[0].value

    pc("ann")  # an evaluator's PC doesn't have the full result
    share.open_setup(setup)
    rate("a", "S1", 5)
    assert create(open_page("page_evaluation", "Results")) is None


def test_real_pdf_has_one_page_per_employee():
    try:
        printout._browser()
    except printout.PrintError:
        pytest.skip("Neither Edge nor Chrome on this computer")
    ready_round()
    for code in ("S1", "S2"):
        rate("a", code, 4)
        rounds.set_comment(rounds.current()["id"], "a", code, "ทำงานละเอียดและตรงเวลา " * 60)
    document = rounds.current()
    people = [p for p in rounds.people(document) if p["code"] in ("S1", "S2")]
    results = {p["code"]: summary.combined(document, p) for p in people}
    data = printout.to_pdf(printout.html(document, people, results, True))
    assert data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") == 2


# --- bonus and payroll ---

BOTH = pytest.mark.parametrize("kind", [pay.BONUS, pay.PAYROLL], ids=lambda k: k.title)


def pay_rows(kind, document=None):
    document = document or rounds.current()
    people, _ = rounds.split_by_criteria(rounds.people(document))
    results = {p["code"]: summary.combined(document, p) for p in people}
    rows = pay.rows(kind, people, results, document[kind.rates],
                    rounds.salaries(document), document[kind.adjustments])
    return {r["Employee Code"]: r for r in rows}


def pay_page(kind, show=True):
    app = open_page("page_pay", function=f"render_{kind.title.lower()}")
    if show:
        app.toggle[0].set_value(True).run()
        assert not app.exception
    return app


def bonus_rows(document=None):
    return pay_rows(pay.BONUS, document)


def bonus_page(show=True):
    return pay_page(pay.BONUS, show)


def grade_boxes(app):
    """Config's two sets of five boxes: bonus months, then payroll %."""
    boxes = [n for n in app.number_input if n.label.startswith("Grade")]
    assert [b.label for b in boxes] == [f"Grade {g}" for g in "ABCDE"] * (len(boxes) // 5)
    return boxes


@pytest.mark.parametrize("rating, letter, expected", [
    (5, "A", 62500), (4, "B", 50000), (3, "C", 25000), (2, "D", 12500), (1, "E", 0),
])
def test_bonus_of_each_grade(rating, letter, expected):
    ready_round({"S1": [["a", 100]]})  # salary 25,000
    rate("a", "S1", rating)
    row = bonus_rows()["S1"]
    assert (row["Grade"], row["Bonus"], row["Note"]) == (letter, expected, None)


@pytest.mark.parametrize("salary, months, expected", [
    (25000, 2.5, 62500), (0, 2, 0), (30000, 0, 0), (12345.67, 1.5, 18518.51),
    (0.29, 0.5, 0.15), (18333.33, 1.1, 20166.66),
])
def test_bonus_rounding(salary, months, expected):
    assert pay.amount(salary, months) == expected


def test_bonus_is_blank_rather_than_zero_when_unknown():
    ready_round({"S1": [["a", 60], ["b", 40]], "S2": [["a", 100]], "S3": [["a", 100]]})
    upload_people(
        employee("S1", "Som", salary=20000), employee("S2", "Suda", salary=None),
        employee("S3", "Mana"), employee("T1", "Boss", level="TOP Management"),
    )
    rate("a", "S1", 5)  # Bob still has to score S1
    rate("a", "S2", 5)
    rows = bonus_rows()
    assert (rows["S1"]["Bonus"], rows["S1"]["Note"]) == (50000, pay.NOT_FINAL)
    assert (rows["S2"]["Bonus"], rows["S2"]["Note"]) == (None, pay.NO_SALARY)
    assert (rows["S3"]["Bonus"], rows["S3"]["Note"]) == (None, pay.NO_SCORE)
    assert "T1" not in rows
    assert pay.total(rows.values()) == 50000
    text = text_of(bonus_page())
    assert "no salary for them: Suda Jaidee" in text
    assert "Not final" in text and "they have no score: Mana Jaidee" in text
    assert "Boss Jaidee (TOP Management)" in text


def test_closed_round_keeps_its_months_and_salaries():
    ready_round({"S1": [["a", 100]]})
    rate("a", "S1", 5)
    first = rounds.current()["id"]
    rounds.start_new("2027")
    rate("a", "S1", 5)
    following = rounds.current()
    following["bonus_months"]["A"] = 4
    rounds.save(following)
    upload_people(employee("S1", salary=30000))

    old = next(r for r in rounds.all_saved() if r["id"] == first)
    assert bonus_rows(old)["S1"]["Bonus"] == 62500
    assert bonus_rows()["S1"]["Bonus"] == 120000
    assert rounds.start_new("2028")["bonus_months"]["A"] == 4


def test_rounds_saved_before_bonuses_existed():
    ready_round({"S1": [["a", 100]]})
    rate("a", "S1", 5)

    def make_old():
        (path,) = pathlib.Path(store.data_dir(), "rounds").iterdir()
        old = json.loads(path.read_text(encoding="utf-8"))
        del old["bonus_months"], old["salaries"], old["adjustments"]
        path.write_text(json.dumps(old), encoding="utf-8")

    make_old()
    assert bonus_rows()["S1"]["Bonus"] == 62500
    rounds.close(rounds.current())
    make_old()
    app = bonus_page(show=False)
    assert rounds.all_saved()[0]["bonus_months"] is None
    assert rounds.current()["bonus_months"]["A"] == 2.5  # the next round
    app.selectbox[0].select(rounds.all_saved()[0]["id"]).run()
    assert not app.exception and not app.dataframe
    assert "closed before the Bonus page was added" in text_of(app)


def test_bonus_page_hides_the_amounts_until_asked():
    ready_round({"S1": [["a", 100]]})
    rate("a", "S1", 5)
    app = bonus_page(show=False)
    assert not {"Salary", "Bonus", "Adjust", "Result"} & set(app.dataframe[0].value.columns)
    assert not app.metric and not app.button
    app = bonus_page()
    assert app.dataframe[0].value["Bonus"].tolist()[0] == 62500
    assert [m.value for m in app.metric] == ["62,500.00", "1 of 3"]


def test_bonus_excel_file_matches_the_table():
    ready_round({"S1": [["a", 100]], "S2": [["a", 100]]})
    upload_people(
        employee("S1", "Som", department="IT"), employee("S2", "Suda", department="HR"),
    )
    rate("a", "S1", 5)
    rounds.set_adjustments(rounds.current()["id"], "adjustments", {"S1": -250.75})
    app = bonus_page()
    app.selectbox[1].select("IT").run()
    assert app.dataframe[0].value["Employee Code"].tolist() == ["S1"]
    app.button[0].click().run()
    assert not app.exception and not app.error
    folder = pathlib.Path(os.environ["TREND_PERFORMANCE_REVIEW_DOWNLOADS"])
    (path,) = folder.iterdir()
    assert path.name == "Bonus 2026 - IT.xlsx"
    sheet = openpyxl.load_workbook(path).active
    headers, row = [[c.value for c in r] for r in sheet.iter_rows()]
    assert headers == app.dataframe[0].value.columns.tolist()
    found = dict(zip(headers, row))
    assert (found["Name"], found["Salary"], found["Bonus months"], found["Bonus"]) == (
        "Som Jaidee", 25000, 2.5, 62500)
    assert (found["Adjust"], found["Result"]) == (-250.75, 62249.25)


def test_a_name_never_becomes_an_excel_formula():
    ready_round()
    rows = [bonus_rows()["S1"] | {"Name": "=1+1"}]
    sheet = openpyxl.load_workbook(io.BytesIO(pay.workbook(pay.BONUS, rows))).active
    assert (sheet["B2"].value, sheet["B2"].data_type) == ("=1+1", "s")


def test_adjusting_a_bonus():
    ready_round({"S1": [["a", 100]], "S2": [["a", 100]], "S3": [["a", 100]]})
    rate("a", "S1", 5)
    rate("a", "S2", 3)
    round_id = rounds.current()["id"]
    rounds.set_adjustments(round_id, "adjustments", {"S1": 1500.5, "S2": -30000, "S3": 700})
    rows = bonus_rows()
    assert [rows["S1"][n] for n in ("Bonus", "Adjust", "Result")] == [62500, 1500.5, 64000.5]
    assert rows["S2"]["Result"] == -5000
    assert (rows["S3"]["Adjust"], rows["S3"]["Result"]) == (700, None)  # no score
    assert pay.total(rows.values()) == 59000.5
    app = bonus_page()
    assert [m.value for m in app.metric] == ["59,000.50", "1 of 3"]
    assert "below 0. Please check Adjust for: Suda Jaidee" in text_of(app)

    rounds.set_adjustments(round_id, "adjustments", {"S1": None, "S2": 0})
    assert rounds.current()["adjustments"] == {"S3": 700}
    assert bonus_rows()["S1"]["Result"] == 62500


def test_adjustments_typed_in_the_table(monkeypatch):
    ready_round({"S1": [["a", 100]], "S2": [["a", 100]]})
    rate("a", "S1", 5)
    round_id = rounds.current()["id"]
    state = {}
    monkeypatch.setattr(page_pay.st, "session_state", state)

    def typed(edits):
        state["k"] = {"edited_rows": edits}
        page_pay._save_adjustments(pay.BONUS, round_id, ["S1", "S2"], "k")
        return rounds.current()["adjustments"]

    assert typed({0: {"Adjust": 500}}) == {"S1": 500}
    assert typed({0: {"Adjust": 500}, 1: {"Adjust": -20.255}}) == {"S1": 500, "S2": -20.26}
    rounds.set_adjustments(round_id, "adjustments", {"S1": 900})  # changed in another window
    assert typed({0: {"Adjust": 500}, 1: {"Adjust": 10}}) == {"S1": 900, "S2": 10}
    assert typed({0: {"Adjust": None}, 1: {"Adjust": 10}}) == {"S2": 10}
    rounds.start_new("2027")
    typed({0: {"Adjust": 1}})
    assert "no longer open" in state["k|error"]
    assert rounds.current()["adjustments"] == {}


def test_a_closed_round_keeps_its_adjustments():
    ready_round({"S1": [["a", 100]]})
    rate("a", "S1", 5)
    first = rounds.current()["id"]
    rounds.set_adjustments(first, "adjustments", {"S1": 100})
    rounds.start_new("2027")
    assert rounds.current()["adjustments"] == {}
    app = bonus_page(show=False)
    app.selectbox[0].select(first).run()
    app.toggle[0].set_value(True).run()
    assert not app.exception
    assert app.dataframe[0].value["Result"].tolist()[0] == 62600
    assert "nothing here changes any more" in text_of(app)
    assert "Type in the Adjust column" not in text_of(app)


def test_bonus_months_are_changed_in_config():
    ready_round({"S1": [["a", 100]]})
    rate("a", "S1", 5)
    app = open_page("page_config")
    boxes = grade_boxes(app)
    assert [b.value for b in boxes] == [2.5, 2, 1, 0.5, 0, 8, 5, 3, 1, 0]
    boxes[0].set_value(3.25)
    next(b for b in app.button if b.label == "Save bonus months").click().run()
    assert not app.exception
    document = rounds.current()
    assert document["bonus_months"] == {"A": 3.25, "B": 2, "C": 1, "D": 0.5, "E": 0}
    assert document["increase_percent"] == {"A": 8, "B": 5, "C": 3, "D": 1, "E": 0}
    assert document["ratings"]["a"]["S1"]  # nothing else changed
    assert bonus_page().dataframe[0].value["Bonus"].tolist()[0] == 81250


@BOTH
def test_pay_pages_before_any_setup_and_on_an_evaluators_pc(pc, kind):
    assert "Upload the employee file" in text_of(pay_page(kind, show=False))
    ready_round()
    setup = share.setup_file(rounds.current(), "a")[1]
    pc("ann")
    share.open_setup(setup)
    app = pay_page(kind, show=False)
    assert "by HR" in text_of(app) and not app.dataframe and not app.toggle
    assert not grade_boxes(open_page("page_config"))


@pytest.mark.parametrize("rating, letter, raised, new", [
    (5, "A", 2000, 27000), (4, "B", 1250, 26250), (3, "C", 750, 25750),
    (2, "D", 250, 25250), (1, "E", 0, 25000),
])
def test_increase_of_each_grade(rating, letter, raised, new):
    ready_round({"S1": [["a", 100]]})  # salary 25,000
    rate("a", "S1", rating)
    row = pay_rows(pay.PAYROLL)["S1"]
    assert (row["Grade"], row["Increase"], row["Result"], row["New salary"]) == (
        letter, raised, raised, new)


def test_new_salary_with_an_adjustment():
    ready_round({"S1": [["a", 100]], "S2": [["a", 100]], "S3": [["a", 100]]})
    upload_people(
        employee("S1", "Som", salary=30000), employee("S2", "Suda", salary=32500.55),
        employee("S3", "Mana", salary=40000),
    )
    rate("a", "S1", 4)
    rate("a", "S2", 3)
    rounds.set_adjustments(rounds.current()["id"], "increase_adjustments", {"S1": 200})
    rows = pay_rows(pay.PAYROLL)
    assert [rows["S1"][n] for n in ("Increase %", "Increase", "Result", "New salary")] == [
        5, 1500, 1700, 31700]
    assert (rows["S2"]["Increase"], rows["S2"]["New salary"]) == (975.02, 33475.57)
    assert (rows["S3"]["Result"], rows["S3"]["New salary"]) == (None, None)  # no score
    # S3 is left out of all three totals, so that they add up.
    app = pay_page(pay.PAYROLL)
    assert [m.value for m in app.metric] == ["62,500.55", "2,675.02", "65,175.57"]
    assert "No increase yet, because they have no score: Mana Jaidee" in text_of(app)


def test_bonus_and_payroll_adjustments_are_separate(monkeypatch):
    ready_round({"S1": [["a", 100]]})
    rate("a", "S1", 5)
    round_id = rounds.current()["id"]
    state = {"k": {"edited_rows": {0: {"Adjust": -3000}}}}
    with monkeypatch.context() as patch:
        patch.setattr(page_pay.st, "session_state", state)
        page_pay._save_adjustments(pay.PAYROLL, round_id, ["S1"], "k")
    assert rounds.current()["increase_adjustments"] == {"S1": -3000}
    assert rounds.current()["adjustments"] == {}
    assert bonus_rows()["S1"]["Result"] == 62500
    app = pay_page(pay.PAYROLL)
    assert app.dataframe[0].value["New salary"].tolist()[0] == 24000
    assert "below 0. Please check Adjust for: Som Jaidee" in text_of(app)


def test_closed_round_keeps_its_payroll():
    ready_round({"S1": [["a", 100]]})
    rate("a", "S1", 5)
    document = rounds.current()
    document["increase_percent"]["A"] = 10
    rounds.save(document)
    rounds.set_adjustments(document["id"], "increase_adjustments", {"S1": 100})
    following = rounds.start_new("2027")
    assert following["increase_percent"]["A"] == 10
    assert following["increase_adjustments"] == {}
    following["increase_percent"]["A"] = 1
    rounds.save(following)
    upload_people(employee("S1", salary=99999))
    old = next(r for r in rounds.all_saved() if r["id"] == document["id"])
    assert pay_rows(pay.PAYROLL, old)["S1"]["New salary"] == 27600


def test_rounds_saved_before_payroll_existed():
    ready_round({"S1": [["a", 100]]})
    rate("a", "S1", 5)
    rounds.close(rounds.current())
    (path,) = pathlib.Path(store.data_dir(), "rounds").iterdir()
    old = json.loads(path.read_text(encoding="utf-8"))
    del old["increase_percent"], old["increase_adjustments"]
    path.write_text(json.dumps(old), encoding="utf-8")
    app = pay_page(pay.PAYROLL, show=False)
    app.selectbox[0].select(old["id"]).run()
    assert not app.exception and not app.dataframe
    assert "closed before the Payroll page was added" in text_of(app)
    assert bonus_rows(rounds.all_saved()[0])["S1"]["Bonus"] == 62500  # still there
    assert rounds.current()["increase_percent"]["A"] == 8


def test_payroll_hides_the_amounts_and_saves_excel():
    ready_round({"S1": [["a", 100]]})
    rate("a", "S1", 5)
    app = pay_page(pay.PAYROLL, show=False)
    assert not set(pay.PAYROLL.amounts) & set(app.dataframe[0].value.columns)
    assert not app.metric and not app.button
    app = pay_page(pay.PAYROLL)
    app.button[0].click().run()
    assert not app.exception and not app.error
    (path,) = pathlib.Path(os.environ["TREND_PERFORMANCE_REVIEW_DOWNLOADS"]).iterdir()
    assert path.name == "Payroll 2026 - All departments.xlsx"
    sheet = openpyxl.load_workbook(path).active
    headers, first, *others = [[c.value for c in r] for r in sheet.iter_rows()]
    assert headers == app.dataframe[0].value.columns.tolist() and len(others) == 2
    found = dict(zip(headers, first))
    assert (found["Increase %"], found["Salary"], found["New salary"]) == (8, 25000, 27000)


def test_config_order_and_payroll_percentages():
    ready_round({"S1": [["a", 100]]})
    rate("a", "S1", 5)
    app = open_page("page_config")
    assert [h.value for h in app.subheader] == [
        "Evaluation round", "Criteria weights", "Evaluators", "Bonus months",
        "Payroll increase (%)",
    ]
    grade_boxes(app)[5].set_value(7.5)
    next(b for b in app.button if b.label == "Save payroll increase (%)").click().run()
    assert not app.exception
    document = rounds.current()
    assert document["increase_percent"] == {"A": 7.5, "B": 5, "C": 3, "D": 1, "E": 0}
    assert document["bonus_months"]["A"] == 2.5
    assert pay_rows(pay.PAYROLL)["S1"]["New salary"] == 26875
