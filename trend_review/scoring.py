"""Scores and grades. Plain calculations, no storage and no Streamlit."""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from .criteria import CRITERIA, GRADES

# Evaluators this far apart on a criterion should talk it through.
GAP_TO_DISCUSS = 2


def as_rating(value):
    """-> 1..5, or None for anything else, blanks included."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number in (1, 2, 3, 4, 5) else None


def round_score(value):
    """2 decimals, halves up: 4.495 -> 4.50. Via Decimal, because in binary
    4.495 is really 4.49499... and would round down."""
    return float(Decimal(str(round(value, 8))).quantize(Decimal("0.01"), ROUND_HALF_UP))


def grade(score):
    """Rounded score -> (letter, meaning)."""
    return next((letter, meaning) for lowest, letter, meaning in GRADES if score >= lowest)


@dataclass
class Score:
    """One evaluator's view of one employee."""

    rated: int
    needed: int
    exact: float | None  # unrounded; None until every criterion is rated
    missing: list = field(default_factory=list)  # criterion ids still to rate

    @property
    def done(self):
        return self.exact is not None


def score(level, ratings, weights):
    """``ratings`` {criterion id: 1-5}, ``weights`` {criterion id: %}."""
    # A criterion set to 0% has been switched off, so it needn't be rated.
    needed = [c.id for c in CRITERIA[level] if weights[c.id] > 0]
    rated = [cid for cid in needed if ratings.get(cid)]
    exact = None
    if needed and len(rated) == len(needed):
        exact = sum(ratings[cid] * weights[cid] for cid in needed) / 100
    missing = [cid for cid in needed if cid not in rated]
    return Score(len(rated), len(needed), exact, missing)


@dataclass
class Combined:
    """All evaluators' scores for one employee put together."""

    evaluators: int
    done: int
    score: float | None = None  # rounded
    by_criterion: dict = field(default_factory=dict)  # id -> weighted average
    to_discuss: set = field(default_factory=set)  # criterion ids


def combine(level, assigned, ratings_by_evaluator, weights):
    """``assigned`` [[evaluator id, %], ...].

    Only evaluators who have rated every criterion count. Their weights are
    scaled up to fill in for those still missing, so with one of two done the
    result is simply that one's score.
    """
    finished = []
    for evaluator, share in assigned:
        ratings = ratings_by_evaluator.get(evaluator, {})
        result = score(level, ratings, weights)
        if result.done:
            finished.append((share, ratings, result.exact))
    combined = Combined(evaluators=len(assigned), done=len(finished))
    if not finished:
        return combined

    total = sum(share for share, _, _ in finished)
    combined.score = round_score(sum(share * exact for share, _, exact in finished) / total)
    for criterion in CRITERIA[level]:
        given = [(share, ratings.get(criterion.id)) for share, ratings, _ in finished]
        if any(rating is None for _, rating in given):
            continue  # a 0% criterion that not everybody rated
        combined.by_criterion[criterion.id] = round_score(
            sum(share * rating for share, rating in given) / total
        )
        values = [rating for _, rating in given]
        if max(values) - min(values) >= GAP_TO_DISCUSS:
            combined.to_discuss.add(criterion.id)
    return combined


def weight_total_ok(values):
    """Whether these % weights add up to 100."""
    return abs(sum(values) - 100) < 0.005
