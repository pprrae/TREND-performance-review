"""Evaluation rounds: weights, evaluators and ratings, one file per round.

rounds\\<id>.json in the data folder:

    name, created_at
    closed_at    None while the round is open; closed rounds are view-only
    managed      True when it came from HR's setup file (an evaluator's PC)
    weights      {level: {criterion id: %}}
    evaluators   {evaluator id: name}
    assignments  {employee code: [[evaluator id, %], ...]}
    ratings      {evaluator id: {employee code: {criterion id: 1-5}}}
    comments     {evaluator id: {employee code: text}}
    people       None while the round uses this PC's uploaded employee file,
                 otherwise the round's own copy of the employee list
    bonus_months, increase_percent
                 {grade: months or %}; None in rounds closed before the Bonus or
                 Payroll page existed
    adjustments, increase_adjustments
                 {employee code: amount added to the bonus or raise, or taken off}
    salaries     {employee code: salary}, kept when HR's round is closed;
                 None until then

A round owns its weights, bonus months and percentages so that changing them
later can't alter results that were already given.

Salaries are kept apart from ``people`` because those records go into the files
sent to evaluators.
"""

import copy
import datetime as dt
import glob
import os
import uuid

from . import leave, store
from .criteria import (
    ALL_IDS, DEFAULT_BONUS_MONTHS, DEFAULT_INCREASE_PERCENT, default_weights, level_key,
)
from .scoring import as_rating, round_score

MAX_EVALUATORS = 3


# --- reading -------------------------------------------------------------


def _folder():
    return os.path.join(store.data_dir(), "rounds")


def _now():
    return dt.datetime.now().isoformat(timespec="microseconds")


def new_id():
    return uuid.uuid4().hex[:12]


def blank(name=None):
    return {
        "version": 1,
        "id": new_id(),
        "name": name or str(dt.date.today().year),
        "created_at": _now(),
        "closed_at": None,
        "managed": False,
        "weights": default_weights(),
        "evaluators": {},
        "assignments": {},
        "ratings": {},
        "comments": {},
        "people": None,
        "bonus_months": dict(DEFAULT_BONUS_MONTHS),
        "adjustments": {},
        "increase_percent": dict(DEFAULT_INCREASE_PERCENT),
        "increase_adjustments": {},
        "salaries": None,
    }


def all_saved():
    """Every saved round, newest first. Raises StoreError if one is damaged:
    skipping it could make a round full of ratings look like it never was."""
    found = []
    for path in glob.glob(os.path.join(glob.escape(_folder()), "*.json")):
        document = store.read_json(path)
        if isinstance(document, dict):
            # Rounds saved before these existed. What the months and percentages
            # would have been in a round that is already closed is not known.
            for key in ("comments", "adjustments", "increase_adjustments"):
                document.setdefault(key, {})
            for key, default in (
                ("bonus_months", DEFAULT_BONUS_MONTHS),
                ("increase_percent", DEFAULT_INCREASE_PERCENT),
            ):
                document.setdefault(
                    key, None if document.get("closed_at") else dict(default)
                )
            document.setdefault("salaries", None)
        if not isinstance(document, dict) or not blank().keys() <= document.keys():
            raise store.StoreError(f"unexpected content in {os.path.basename(path)}")
        found.append(document)
    return sorted(found, key=lambda r: r["created_at"], reverse=True)


def current():
    """The open round. Until something is saved to it, it only exists in
    memory, so just opening the app leaves nothing behind."""
    saved = all_saved()
    for document in saved:
        if document["closed_at"] is None:
            return document
    return _next_after(saved[0]) if saved else blank()


def to_choose_from(document):
    """The open round and the closed ones, newest first. Opening a setup file
    after clear() leaves clear()'s empty round behind, still open: not a round
    anyone worked in, so it isn't offered."""
    others = [r for r in all_saved() if r["closed_at"] and r["id"] != document["id"]]
    return sorted([document, *others], key=lambda r: r["created_at"], reverse=True)


def save(document):
    store.write_json(os.path.join(_folder(), f"{document['id']}.json"), document)


def has_content(document):
    return bool(document["evaluators"] or any(document["ratings"].values()))


# --- people --------------------------------------------------------------


def people(document):
    """Employees of this round: dicts with code, name, department, level, ..."""
    if document["people"] is not None:
        return document["people"]
    return uploaded_people()


def uploaded_people():
    """Current employees from the uploaded files, with their leave totals.

    Field by field on purpose: these records go into the files sent to
    evaluators, so salaries must stay out.
    """
    employees, leave_data = store.load(store.EMPLOYEES), store.load(store.LEAVE)
    if employees is None:
        return []
    table, _ = leave.build_table(
        employees["records"], leave_data["records"] if leave_data else None
    )
    return [
        {
            "code": row["Employee Code"],
            "name": f"{row['Name']} {row['Surname']}".strip(),
            "department": row["Department"] or "(no department)",
            "level": row["Level"],
            "service": row["Year of Service"],
            # None, not NaN, when there is no leave file: this goes into JSON.
            "leave": {
                column: None if leave_data is None else row[column]
                for column in leave.LEAVE_COLUMNS
            },
        }
        for row in table.to_dict("records")
    ]


def salaries(document):
    """{employee code: salary}, without those that are blank: as they were when
    the round was closed, or for an open round, from the uploaded file."""
    if document["salaries"] is not None:
        return document["salaries"]
    employees = store.load(store.EMPLOYEES)
    return {
        e["code"]: e["salary"]
        for e in (employees["records"] if employees else [])
        if e.get("salary") is not None  # not in files saved by older versions
    }


def split_by_criteria(everyone):
    """-> (people whose level has criteria, the others)."""
    with_criteria = [p for p in everyone if level_key(p["level"])]
    without = [p for p in everyone if not level_key(p["level"])]
    return with_criteria, without


def ratings_of(document, evaluator, code):
    return document["ratings"].get(evaluator, {}).get(code, {})


def comment_of(document, evaluator, code):
    return document["comments"].get(evaluator, {}).get(code, "")


def assigned_to(document, evaluator):
    """Codes of the employees this evaluator scores."""
    return {
        code for code, pairs in document["assignments"].items()
        if any(eid == evaluator for eid, _ in pairs)
    }


# --- changing ------------------------------------------------------------


def _still_open(round_id):
    """A fresh copy from disk, so that saving one evaluator's work never
    overwrites another's."""
    document = current()
    if document["id"] != round_id:
        raise ValueError("This round is no longer open.")
    return document


def set_ratings(round_id, evaluator, changes):
    """``changes`` [(employee code, criterion id, rating or None)]"""
    document = _still_open(round_id)
    ratings = document["ratings"].setdefault(evaluator, {})
    for code, criterion, value in changes:
        if criterion not in ALL_IDS:
            raise ValueError(f"Unknown criterion {criterion}")
        rating = as_rating(value)
        if rating is None:
            ratings.get(code, {}).pop(criterion, None)
        else:
            ratings.setdefault(code, {})[criterion] = rating
    save(document)


def set_comment(round_id, evaluator, code, text):
    document = _still_open(round_id)
    comments = document["comments"].setdefault(evaluator, {})
    if text.strip():
        comments[code] = text.strip()
    else:
        comments.pop(code, None)
    save(document)


def set_adjustments(round_id, field, changes):
    """``field`` "adjustments" or "increase_adjustments", ``changes``
    {employee code: amount, or None to clear it}"""
    document = _still_open(round_id)
    for code, value in changes.items():
        if value:
            document[field][code] = round_score(value)
        else:
            document[field].pop(code, None)
    save(document)


def update_evaluators(document, names):
    """``names`` [(evaluator id or None for a new one, name)]: the full new
    list. Raises ValueError, with a message for the user, if it can't be."""
    cleaned = [(eid, " ".join(str(name or "").split())) for eid, name in names]
    cleaned = [(eid, name) for eid, name in cleaned if name]
    seen = set()
    for _, name in cleaned:
        if name.casefold() in seen:
            raise ValueError(f"{name} is in the list twice.")
        seen.add(name.casefold())

    kept = {eid for eid, _ in cleaned if eid}
    problems = []
    for eid, name in document["evaluators"].items():
        if eid in kept:
            continue
        if any(document["ratings"].get(eid, {}).values()):
            problems.append(f"{name} has already given ratings and can't be removed.")
        elif document["comments"].get(eid):
            problems.append(f"{name} has already written comments and can't be removed.")
        elif assigned_to(document, eid):
            problems.append(
                f"{name} is still assigned to employees. Take them out of the table "
                "below and click Save evaluators first."
            )
    if problems:
        raise ValueError("\n\n".join(problems))
    document["evaluators"] = {eid or new_id(): name for eid, name in cleaned}


def check_assignment(pairs):
    """What's wrong with one employee's evaluators, or None."""
    if not pairs:
        return None  # not assigned yet
    ids = [eid for eid, _ in pairs]
    if len(set(ids)) != len(ids):
        return "the same evaluator is chosen twice"
    if any(not weight or weight <= 0 for _, weight in pairs):
        return "every evaluator needs a weight above 0"
    total = sum(weight for _, weight in pairs)
    if abs(total - 100) >= 0.005:
        return f"weights add up to {total:g}%, not 100%"
    return None


def _next_after(previous, name=None):
    following = blank(name)
    for key in ("weights", "evaluators", "assignments"):
        following[key] = copy.deepcopy(previous[key])
    for key in ("bonus_months", "increase_percent"):
        if previous[key]:
            following[key] = dict(previous[key])
    return following


def close(document):
    """Freeze a round, employee list and salaries included, so results still
    show people who leave afterwards, and bonuses and raises stay what they were."""
    if not document["managed"]:
        kept = {p["code"] for p in people(document)}
        document["salaries"] = {
            code: salary for code, salary in salaries(document).items() if code in kept
        }
    document["people"] = people(document)
    document["closed_at"] = _now()
    save(document)


def start_new(name):
    """Close the current round and open the next with the same settings."""
    previous = current()
    close(previous)
    following = _next_after(previous, name)
    save(following)
    return following


def clear(document):
    """Put the open round aside and start it again without evaluators, ratings,
    comments and adjustments. Its name, weights, bonus months and percentages stay.
    A round from HR's setup file becomes this PC's own.

    The old round isn't deleted but moved out of rounds\\ -> its new path. The
    round gets a new id, so score files made for the old one can't be imported.
    """
    again = blank(document["name"])
    for key in ("weights", "bonus_months", "increase_percent"):
        again[key] = copy.deepcopy(document[key])
    old = os.path.join(_folder(), f"{document['id']}.json")
    folder = os.path.join(
        store.data_dir(), "cleared rounds", f"{dt.datetime.now():%Y-%m-%d %H%M%S}"
    )
    os.makedirs(folder, exist_ok=True)
    # The same file name, so that moving it back is enough to restore it.
    backup = os.path.join(folder, os.path.basename(old))
    os.replace(old, backup)
    try:
        save(again)
    except OSError:
        os.replace(backup, old)
        raise
    return backup
