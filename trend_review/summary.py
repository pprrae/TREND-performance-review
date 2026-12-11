"""The whole round at a glance: everyone's result, and how the evaluators
compare. Plain calculations, no Streamlit."""

from . import rounds
from .criteria import GRADES, level_key
from .scoring import combine, grade, round_score, score

NO_SCORE = "No score"


def own_score(document, evaluator, person):
    """One evaluator's Score for one employee."""
    level = level_key(person["level"])
    return score(
        level,
        rounds.ratings_of(document, evaluator, person["code"]),
        document["weights"][level],
    )


def combined(document, person):
    """All evaluators' scores for one employee put together."""
    level = level_key(person["level"])
    code = person["code"]
    assigned = document["assignments"].get(code, [])
    return combine(
        level,
        assigned,
        {eid: rounds.ratings_of(document, eid, code) for eid, _ in assigned},
        document["weights"][level],
    )


def everyone(people, results):
    """One row per employee, best score first, those without a score last.
    ``results`` {employee code: Combined}"""
    rows = []
    for person in people:
        result = results[person["code"]]
        rows.append({
            "Employee Code": person["code"],
            "Name": person["name"],
            "Department": person["department"],
            "Level": person["level"],
            "Final score": result.score,
            "Grade": None if result.score is None else grade(result.score)[0],
            "Evaluators done": (
                f"{result.done} of {result.evaluators}" if result.evaluators
                else "none assigned"
            ),
        })
    return sorted(
        rows,
        key=lambda r: (
            r["Final score"] is None, -(r["Final score"] or 0), r["Employee Code"]
        ),
    )


def grade_counts(rows):
    """{"A": 3, ..., "E": 0, NO_SCORE: 5}"""
    counts = {letter: 0 for _, letter, _ in GRADES} | {NO_SCORE: 0}
    for row in rows:
        counts[row["Grade"] or NO_SCORE] += 1
    return counts


def evaluators(document, people):
    """One row per evaluator who has employees to score.

    Evaluators score different people, so one average can be lower simply
    because that evaluator has weaker people. "Compared with others" is fairer:
    it only looks at employees who have also been scored by someone else, and
    takes the average difference to what the others gave them.
    """
    exact = {
        p["code"]: {
            eid: own_score(document, eid, p).exact
            for eid, _ in document["assignments"].get(p["code"], [])
        }
        for p in people
    }
    rows = []
    for evaluator, name in document["evaluators"].items():
        assigned = [scores for scores in exact.values() if evaluator in scores]
        if not assigned:
            continue
        given = [s[evaluator] for s in assigned if s[evaluator] is not None]
        differences = []
        for scores in assigned:
            others = [v for eid, v in scores.items() if eid != evaluator and v is not None]
            if scores[evaluator] is not None and others:
                differences.append(scores[evaluator] - sum(others) / len(others))
        rows.append({
            "Evaluator": name,
            "Finished": f"{len(given)} of {len(assigned)}",
            "Average score": _average(given),
            "Lowest": round_score(min(given)) if given else None,
            "Highest": round_score(max(given)) if given else None,
            "Compared with others": _average(differences),
            "Employees compared": len(differences),
        })
    return rows


def _average(values):
    # "+ 0.0" turns -0.0 into 0.0
    return round_score(sum(values) / len(values)) + 0.0 if values else None
