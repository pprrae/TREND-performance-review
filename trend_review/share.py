"""Files for scoring on separate PCs.

    HR's PC  --setup file-->  evaluator's PC  --score file-->  HR's PC

A setup file is made for one evaluator and holds only the people they score.
Files are plain JSON, readable by anyone who gets hold of them.
"""

import datetime as dt
import json
import os
import re

from . import rounds
from .criteria import ALL_IDS, CRITERIA, level_key
from .scoring import as_rating, score

SETUP = "trend-review-setup"
SCORES = "trend-review-scores"
VERSION = 1


class ShareError(Exception):
    """The file can't be used. The message is shown to the user as is."""


# --- writing -------------------------------------------------------------


def setup_file(document, evaluator):
    """-> (file name, bytes)"""
    codes = rounds.assigned_to(document, evaluator)
    with_criteria, _ = rounds.split_by_criteria(rounds.people(document))
    people = [p for p in with_criteria if p["code"] in codes]
    return _pack(SETUP, document, evaluator, "Evaluation setup", {
        "weights": document["weights"],
        "people": people,
    })


def score_file(document, evaluator):
    """-> (file name, bytes)"""
    return _pack(SCORES, document, evaluator, "Evaluation scores", {
        "ratings": {
            code: ratings
            for code, ratings in document["ratings"].get(evaluator, {}).items()
            if ratings
        },
        "comments": document["comments"].get(evaluator, {}),
    })


def _pack(kind, document, evaluator, title, content):
    name = document["evaluators"][evaluator]
    data = json.dumps({
        "type": kind,
        "version": VERSION,
        "round_id": document["id"],
        "round_name": document["name"],
        "evaluator_id": evaluator,
        "evaluator_name": name,
        "created_at": dt.datetime.now().isoformat(timespec="seconds"),
        **content,
    }, ensure_ascii=False, indent=1)
    return file_name(title, document, name, "json"), data.encode("utf-8")


def file_name(title, document, subject, extension):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", f"{title} {document['name']} - {subject}")
    return f"{text}.{extension}"


def save_to_downloads(name, data):
    """Write into the Downloads folder and return the path.

    Written from Python rather than served as a browser download, because the
    desktop window (pywebview) silently cancels those. Never overwrites: an
    existing file gets " (2)", " (3)", ... instead.
    """
    home = os.path.expanduser("~")
    folder = os.environ.get("TREND_PERFORMANCE_REVIEW_DOWNLOADS")  # used by tests
    folder = folder or os.path.join(home, "Downloads")
    if not os.path.isdir(folder):
        folder = home
    base, extension = os.path.splitext(name)
    path = os.path.join(folder, name)
    counter = 2
    while os.path.exists(path):
        path = os.path.join(folder, f"{base} ({counter}){extension}")
        counter += 1
    with open(path, "wb") as stream:
        stream.write(data)
    return path


# --- reading -------------------------------------------------------------


def _unpack(data, kind):
    try:
        content = json.loads(data.decode("utf-8-sig"))
    except ValueError as exc:
        raise ShareError("This is not a file made by this program.") from exc
    found = content.get("type") if isinstance(content, dict) else None
    if found not in (SETUP, SCORES):
        raise ShareError("This is not a file made by this program.")
    if found != kind:
        raise ShareError(
            "This is a score file. A setup file is needed here."
            if kind == SETUP else
            "This is a setup file. A score file is needed here."
        )
    if content.get("version") != VERSION:
        raise ShareError(
            "This file was made by a different version of the program. "
            "Please update both PCs to the same version."
        )
    return content


def open_setup(data):
    """Take in HR's setup file on an evaluator's PC. Returns its content."""
    content = _unpack(data, SETUP)
    try:
        weights = {
            level: {c.id: float(content["weights"][level][c.id]) for c in group}
            for level, group in CRITERIA.items()
        }
        people = [
            {key: person[key] for key in ("code", "name", "department", "level", "leave")}
            # Not in setup files made before it was added.
            | {"service": str(person.get("service") or "")}
            for person in content["people"]
        ]
        evaluator, name = str(content["evaluator_id"]), str(content["evaluator_name"])
        round_id, round_name = str(content["round_id"]), str(content["round_name"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ShareError("This setup file is damaged. Please ask HR for a new one.") from exc
    # The id becomes a file name, so don't take whatever the file says.
    if not re.fullmatch(r"[0-9a-f]{12}", round_id):
        raise ShareError("This setup file is damaged. Please ask HR for a new one.")
    if not people:
        raise ShareError("This setup file has no employees in it.")

    document = rounds.current()
    if not document["managed"] and rounds.has_content(document):
        # Opening it would push aside the round everyone's scores go into.
        raise ShareError(
            "This PC already holds its own evaluation round, with evaluators set up "
            "in Config. Setup files are for the evaluators' PCs."
        )
    if document["id"] != round_id:
        if any(r["id"] == round_id for r in rounds.all_saved()):
            raise ShareError(f"Round {round_name} has already been closed on this PC.")
        if document["managed"]:
            rounds.close(document)
        document = rounds.blank(round_name)
        document.update(id=round_id, managed=True, people=[])

    # Two evaluators may share this PC, each with a setup file of their own,
    # so only this evaluator's part is replaced. Ratings are always kept.
    document["name"] = round_name
    document["weights"] = weights
    document["evaluators"][evaluator] = name
    assignments = {}
    for code, pairs in document["assignments"].items():
        others = [pair for pair in pairs if pair[0] != evaluator]
        if others:
            assignments[code] = others
    for person in people:
        assignments.setdefault(person["code"], []).append([evaluator, 100])
    merged = {p["code"]: p for p in document["people"]} | {p["code"]: p for p in people}
    document["assignments"] = assignments
    document["people"] = [p for code, p in merged.items() if code in assignments]
    rounds.save(document)
    return content


def read_scores(data, document):
    """Check a score file against HR's round, without importing it yet.

    -> {"evaluator", "name", "ratings", "comments", "people", "finished", "not_assigned",
        "replaces"}

    "comments" is None for a file from before comments existed. Importing it
    leaves the comments saved here alone.
    """
    content = _unpack(data, SCORES)
    if content.get("round_id") != document["id"]:
        raise ShareError(
            f"These scores are for round {content.get('round_name')}, "
            f"not for the current round {document['name']}."
        )
    evaluator = content.get("evaluator_id")
    if evaluator not in document["evaluators"]:
        raise ShareError(
            f"{content.get('evaluator_name')} is not in this round's evaluator list."
        )
    ratings = {}
    try:
        for code, given in content["ratings"].items():
            for criterion, value in given.items():
                if criterion not in ALL_IDS or as_rating(value) is None:
                    raise ValueError
            ratings[code] = {criterion: as_rating(v) for criterion, v in given.items()}
        comments = content.get("comments")
        if comments is not None:
            if not all(isinstance(text, str) for text in comments.values()):
                raise ValueError
    except (KeyError, AttributeError, ValueError) as exc:
        raise ShareError("This score file is damaged. Please ask for a new one.") from exc

    assigned = rounds.assigned_to(document, evaluator)
    with_criteria, _ = rounds.split_by_criteria(rounds.people(document))
    levels = {p["code"]: level_key(p["level"]) for p in with_criteria}
    kept = {code: given for code, given in ratings.items() if code in assigned}
    finished = sum(
        1 for code, given in kept.items()
        if code in levels
        and score(levels[code], given, document["weights"][levels[code]]).done
    )
    if comments is not None:
        kept_comments = {code: text for code, text in comments.items() if code in assigned}
    else:
        kept_comments = None
    existing = {c: g for c, g in document["ratings"].get(evaluator, {}).items() if g}
    existing_comments = document["comments"].get(evaluator, {})
    return {
        "evaluator": evaluator,
        "name": document["evaluators"][evaluator],
        "ratings": kept,
        "comments": kept_comments,
        "people": len(assigned & levels.keys()),
        "finished": finished,
        "not_assigned": sorted((ratings.keys() | (comments or {}).keys()) - assigned),
        "replaces": (bool(existing) and existing != kept) or (
            kept_comments is not None
            and bool(existing_comments) and existing_comments != kept_comments
        ),
    }


def import_scores(checked):
    """Store what read_scores() returned, replacing that evaluator's work."""
    document = rounds.current()
    document["ratings"][checked["evaluator"]] = checked["ratings"]
    if checked["comments"] is not None:
        document["comments"][checked["evaluator"]] = checked["comments"]
    rounds.save(document)
