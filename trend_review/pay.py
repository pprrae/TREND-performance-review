"""Bonus and payroll: (rate of the employee's grade x salary) + adjust = result.
Plain calculations and the Excel file, no Streamlit."""

import io
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from . import summary

NOT_FINAL, NO_SCORE, NO_SALARY = "Not final", "No score yet", "No salary"


@dataclass(frozen=True)
class Kind:
    """What differs between the Bonus and the Payroll page."""

    title: str
    rates: str  # the round's field with {grade: rate}
    adjustments: str  # the round's field with {employee code: amount}
    rate: str  # column with the rate of the employee's grade
    pay: str  # column with rate x salary
    per: int = 1  # 100 when the rate is a percentage
    new_salary: bool = False  # add a column with salary + result

    @property
    def amounts(self):
        """Columns kept off the screen until the user asks for them."""
        extra = [NEW_SALARY] if self.new_salary else []
        return ["Salary", self.pay, "Adjust", "Result", *extra]

    @property
    def unit(self):
        return "%" if self.per == 100 else ""


NEW_SALARY = "New salary"
BONUS = Kind("Bonus", "bonus_months", "adjustments", "Bonus months", "Bonus")
PAYROLL = Kind(
    "Payroll", "increase_percent", "increase_adjustments", "Increase %", "Increase",
    per=100, new_salary=True,
)


def amount(salary, rate, per=1):
    """Rounded to 2 decimals, halves up. Via Decimal: 0.145 is not exactly
    that in binary, and would round down."""
    exact = Decimal(str(salary)) * Decimal(str(rate)) / per
    return float(exact.quantize(Decimal("0.01"), ROUND_HALF_UP))


def _add(values):
    """Without the noise of adding floats: 0.1 + 0.2 is 0.3."""
    return float(sum(Decimal(str(value)) for value in values))


def rows(kind, people, results, rates, salaries, adjustments):
    """One row per employee, best score first.

    ``results`` {employee code: Combined}, ``rates`` {grade: months or %},
    ``salaries`` and ``adjustments`` {employee code: amount}. The calculated
    amounts are None, never 0, when the grade or salary is missing, even if
    there is an adjustment.
    """
    found = []
    for row in summary.everyone(people, results):
        code, grade = row["Employee Code"], row["Grade"]
        # These go last, so that the whole calculation fits on the screen.
        level, evaluators_done = row.pop("Level"), row.pop("Evaluators done")
        salary = salaries.get(code)
        known = grade is not None and salary is not None
        row[kind.rate] = None if grade is None else rates[grade]
        row["Salary"] = salary
        row[kind.pay] = amount(salary, rates[grade], kind.per) if known else None
        row["Adjust"] = adjustments.get(code)
        row["Result"] = _add([row[kind.pay], row["Adjust"] or 0]) if known else None
        if kind.new_salary:
            row[NEW_SALARY] = _add([salary, row["Result"]]) if known else None
        row["Level"], row["Evaluators done"] = level, evaluators_done
        if grade is None:
            row["Note"] = NO_SCORE
        elif salary is None:
            row["Note"] = NO_SALARY
        else:
            result = results[code]
            row["Note"] = NOT_FINAL if result.done < result.evaluators else None
        found.append(row)
    return found


def total(rows, column="Result"):
    """Only of employees with a result, so that totals of several columns
    are about the same people."""
    return _add(r[column] for r in rows if r["Result"] is not None)


def workbook(kind, rows):
    """The rows as an .xlsx file -> bytes. ``rows`` must not be empty."""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = kind.title
    headers = list(rows[0])
    formats = {"Final score": "0.00"} | dict.fromkeys(kind.amounts, "#,##0.00")
    sheet.append(headers)
    for row in rows:
        sheet.append(list(row.values()))
    for number, header in enumerate(headers, start=1):
        cells = [cell for (cell,) in sheet.iter_rows(min_col=number, max_col=number)]
        cells[0].font = Font(bold=True)
        for cell in cells[1:]:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # a name starting with "=" is not a formula
            elif header in formats:
                cell.number_format = formats[header]
        longest = max(len(str(cell.value or "")) for cell in cells)
        sheet.column_dimensions[get_column_letter(number)].width = max(12, longest + 3)
    sheet.freeze_panes = "A2"
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()
