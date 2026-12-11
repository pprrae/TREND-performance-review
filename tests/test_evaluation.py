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
    loader, page_config, page_evaluation, printout, rounds, scoring, share, store, summary,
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


def open_page(name, view=None):
    app = AppTest.from_string(
        f"import sys; sys.path.insert(0, {str(ROOT)!r})\n"
        f"from trend_review import {name}\n{name}.render()",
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
    assert "view-only" in text_of(app) and not app.button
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


def test_salaries_stay_out_of_rounds_and_shared_files():
    ready_round()
    upload_people(employee("S1", salary=98765), employee("S2", salary=98765))
    rate("a", "S1", 4)
    document = rounds.current()
    assert b"98765" not in share.setup_file(document, "a")[1]
    assert b"98765" not in share.score_file(document, "a")[1]
    rounds.close(document)
    for path in pathlib.Path(store.data_dir(), "rounds").iterdir():
        text = path.read_text(encoding="utf-8")
        assert "98765" not in text and "salary" not in text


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
        printout._edge()
    except printout.PrintError:
        pytest.skip("Edge not on this PC")
    ready_round()
    for code in ("S1", "S2"):
        rate("a", code, 4)
        rounds.set_comment(rounds.current()["id"], "a", code, "ทำงานละเอียดและตรงเวลา " * 60)
    document = rounds.current()
    people = [p for p in rounds.people(document) if p["code"] in ("S1", "S2")]
    results = {p["code"]: summary.combined(document, p) for p in people}
    data = printout.to_pdf(printout.html(document, people, results, True))
    assert data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") == 2
