"""Printed results: one A4 page per employee, as a PDF.

The page is written as HTML and turned into a PDF by a Chromium browser,
which places Thai vowels and tone marks correctly: Microsoft Edge, which every
Windows 10/11 PC has, or Google Chrome. On a Mac either of the two is used,
whichever is installed.
"""

import datetime as dt
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
from html import escape

from . import rounds
from .criteria import CRITERIA, GRADES, LEVELS, level_key
from .scoring import grade, round_score, score

COMPANY_TH = "บริษัท เทรนด์ อิเลคทรอนิคส์ (ประเทศไทย) จำกัด"
COMPANY_EN = "TREND Electronics (Thailand) Co., Ltd."
LEAVE_LABELS = [
    ("Sick Leave", "ลาป่วย (Sick)"),
    ("Business Leave", "ลากิจ (Business)"),
    ("Leave without pay", "ลาไม่รับค่าจ้าง (Without pay)"),
]
BROWSER_TIMEOUT = 60  # seconds


class PrintError(Exception):
    """No PDF could be made. The message is shown to the user as is."""


# --- page ----------------------------------------------------------------

_STYLE = """
@page { size: A4; margin: 10mm 12mm; }
* { box-sizing: border-box; }
body { margin: 0; color: #1f2328; background: #fff;
       font: 10pt/1.4 "Leelawadee UI", "Sukhumvit Set", Thonburi, Tahoma, sans-serif; }
/* 1mm short of the printable height, so rounding can't push out a blank page */
.page { width: 186mm; min-height: 276mm; display: flex; flex-direction: column;
        break-after: page; }
.page:last-child { break-after: auto; }
header { display: flex; justify-content: space-between; align-items: flex-end;
         border-bottom: 2px solid #1f2328; padding-bottom: 2mm; }
h1 { font-size: 15pt; line-height: 1.3; margin: 0; }
h2 { font-size: 10.5pt; margin: 5mm 0 1.5mm; }
.small { font-size: 8.5pt; color: #57606a; }
.right { text-align: right; }
dl { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 2mm 6mm; margin: 4mm 0 0; }
dt { font-size: 8.5pt; color: #57606a; }
dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
table { width: 100%; border-collapse: collapse; }
th, td { border: 1px solid #c9ced4; padding: 1.2mm 2mm; text-align: left; }
th { background: #f1f3f5; font-size: 9pt; }
td.number, th.number { text-align: right; white-space: nowrap; }
th.evaluator { white-space: normal; overflow-wrap: anywhere; max-width: 28mm; }
.result { display: flex; align-items: center; gap: 8mm; margin-top: 4mm;
          border: 1.5px solid #1f2328; padding: 2.5mm 4mm; break-inside: avoid; }
.result b { font-size: 18pt; line-height: 1.2; }
.printed { margin-top: 5mm; }
.draft { margin-top: 3mm; padding: 2mm 3mm; border: 1px solid #b35900; color: #8a4500; }
.comment { white-space: pre-wrap; overflow-wrap: anywhere; margin: 0 0 2mm;
           padding-left: 3mm; border-left: 2px solid #c9ced4; }
.sign { display: grid; grid-template-columns: 1fr 1fr; gap: 14mm;
        margin-top: auto; padding-top: 14mm; text-align: center; break-inside: avoid; }
.sign div { border-top: 1px solid #1f2328; padding-top: 1.5mm; }
"""

# Long comments: shrink them, and then the whole page, until it fits on one
# sheet. Below the limits it would be unreadable, so it runs on to a second.
_FIT = """
for (const page of document.querySelectorAll('.page')) {
  const limit = page.getBoundingClientRect().width / 186 * 276 + 1;
  const tooTall = () => page.getBoundingClientRect().height > limit;
  const comments = page.querySelector('.comments');
  for (let size = 100; tooTall() && size > 75; size -= 5) comments.style.fontSize = size + '%';
  const content = page.querySelector('.content');
  for (let size = 100; tooTall() && size > 75; size -= 2.5) content.style.zoom = size / 100;
}
"""


def html(document, people, results, show_evaluators=False):
    """``results`` {employee code: Combined}. ``show_evaluators`` adds each
    evaluator's name and own ratings; otherwise only combined figures appear."""
    pages = "".join(
        _page(document, person, results[person["code"]], show_evaluators)
        for person in people
    )
    return (
        '<!DOCTYPE html><html lang="th"><head><meta charset="utf-8">'
        f"<title>Performance evaluation {escape(document['name'])}</title>"
        f"<style>{_STYLE}</style></head><body>{pages}<script>{_FIT}</script></body></html>"
    )


def _page(document, person, result, show_evaluators):
    level = level_key(person["level"])
    weights = document["weights"][level]
    assigned = document["assignments"].get(person["code"], [])
    shown = assigned if show_evaluators else []

    facts = [
        ("ชื่อ (Name)", person["name"]),
        ("รหัสพนักงาน (Employee code)", person["code"]),
        ("แผนก (Department)", person["department"]),
        ("ระดับ (Level)", LEVELS[level]),
        ("อายุงาน (Year of service)", person.get("service") or "–"),
        ("รอบประเมิน (Round)", document["name"]),
        *(
            (f"{label}, วัน (days)", _number(person["leave"].get(column)))
            for column, label in LEAVE_LABELS
        ),
    ]
    given = {eid: rounds.ratings_of(document, eid, person["code"]) for eid, _ in shown}
    rows = "".join(
        f"<tr><td>{escape(criterion.name)}</td>"
        f'<td class="number">{weights[criterion.id]:g}%</td>'
        + "".join(
            f'<td class="number">{_number(given[eid].get(criterion.id))}</td>'
            for eid, _ in shown
        )
        + f'<td class="number"><b>{_number(result.by_criterion.get(criterion.id))}</b></td></tr>'
        for criterion in CRITERIA[level]
        if weights[criterion.id] > 0  # 0% is switched off
    )
    totals = ""
    if shown:
        own = [score(level, given[eid], weights) for eid, _ in shown]
        totals = (
            '<tr><td colspan="2"><b>คะแนนรวมของผู้ประเมิน (Evaluator\'s score)</b></td>'
            + "".join(
                f'<td class="number"><b>{_score(round_score(s.exact) if s.done else None)}</b></td>'
                for s in own
            )
            + f'<td class="number"><b>{_score(result.score)}</b></td></tr>'
        )
    headers = "".join(
        f'<th class="number evaluator">{escape(document["evaluators"].get(eid, "?"))}'
        f" ({share:g}%)</th>"
        for eid, share in shown
    )

    letter, meaning = ("–", "") if result.score is None else grade(result.score)
    draft = ""
    if result.done < result.evaluators:
        draft = (
            '<div class="draft">ยังไม่ใช่ผลสุดท้าย (Not final): '
            f"{result.done} of {result.evaluators} evaluators have finished.</div>"
        )
    comments = [
        (document["evaluators"].get(eid, "?"), rounds.comment_of(document, eid, person["code"]))
        for eid, _ in assigned
    ]
    written = "".join(
        (f'<div class="small">{escape(name)}</div>' if show_evaluators else "")
        + f'<div class="comment">{escape(text)}</div>'
        for name, text in comments if text
    ) or "–"
    scale = " &nbsp; ".join(
        f"{g} ≥ {lowest:.2f}" if lowest else f"{g} &lt; {GRADES[-2][0]:.2f}"
        for lowest, g, _ in GRADES
    )
    return f"""<section class="page"><div class="content">
<header><div><h1>ผลการประเมินผลการปฏิบัติงาน</h1><div>Performance Evaluation</div></div>
<div class="right small">{COMPANY_TH}<br>{COMPANY_EN}<br>เอกสารลับ (Confidential)</div></header>
<dl>{"".join(f"<div><dt>{label}</dt><dd>{escape(str(value))}</dd></div>" for label, value in facts)}</dl>
{draft}
<h2>คะแนนรายหัวข้อ (Ratings, 1 to 5)</h2>
<table><thead><tr><th>หัวข้อ (Criterion)</th><th class="number">น้ำหนัก (Weight)</th>{headers}
<th class="number">คะแนน (Rating)</th></tr></thead><tbody>{rows}{totals}</tbody></table>
<div class="result"><div><div class="small">คะแนนรวม (Final score)</div><b>{_score(result.score)}</b></div>
<div><div class="small">เกรด (Grade)</div><b>{letter}</b></div><div>{escape(meaning)}
<div class="small">{scale}</div></div></div>
<h2>ความเห็นของผู้ประเมิน (Comments)</h2><div class="comments">{written}</div>
</div><div class="sign"><div>พนักงาน (Employee)<br><span class="small">วันที่ (Date) ____ / ____ / ______</span></div>
<div>ผู้ประเมิน (Evaluator)<br><span class="small">วันที่ (Date) ____ / ____ / ______</span></div></div>
<div class="small right printed">พิมพ์เมื่อ (Printed) {dt.date.today():%d/%m/%Y}</div></section>"""


def _number(value):
    return "–" if value is None else f"{value:g}"


def _score(value):
    return "–" if value is None else f"{value:.2f}"


# --- PDF -----------------------------------------------------------------


def _browser_candidates():
    """(name, path) of each browser that can make the PDF, best first."""
    if sys.platform == "darwin":
        apps = [os.path.join(root, "Applications")
                for root in ("/", os.path.expanduser("~"))]
        return [
            (name, os.path.join(folder, f"{name}.app", "Contents", "MacOS", name))
            for name in ("Microsoft Edge", "Google Chrome")
            for folder in apps
        ]
    roots = [os.environ.get(v, "") for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    return [
        ("Microsoft Edge", os.path.join(root, "Microsoft", "Edge", "Application", "msedge.exe"))
        for root in roots
    ] + [
        ("Google Chrome", os.path.join(root, "Google", "Chrome", "Application", "chrome.exe"))
        for root in roots
    ]


def _browser():
    """(name, path) of the browser that makes the PDF."""
    for name, path in _browser_candidates():
        if os.path.isfile(path):
            return name, path
    raise PrintError(
        "Neither Microsoft Edge nor Google Chrome was found on this computer. "
        "One of them is needed to make the PDF."
    )


def to_pdf(page):
    """HTML text -> PDF bytes."""
    name, browser = _browser()
    deadline = time.monotonic() + BROWSER_TIMEOUT
    # A profile folder of its own: otherwise a browser window that is already
    # open would take over the job, and nothing would be written. It also holds
    # the page itself, which is personal data and goes when the folder does.
    folder = tempfile.mkdtemp(prefix="trend-review-")
    try:
        source, target = pathlib.Path(folder, "page.html"), pathlib.Path(folder, "page.pdf")
        source.write_text(page, encoding="utf-8")
        try:
            done = subprocess.run(
                [
                    browser, "--headless", "--disable-gpu",
                    # Edge on Windows returns too early without it; Chrome ignores it.
                    "--edge-skip-compat-layer-relaunch",
                    "--no-first-run", "--disable-extensions",
                    f"--user-data-dir={pathlib.Path(folder, 'profile')}",
                    "--no-pdf-header-footer", f"--print-to-pdf={target}", source.as_uri(),
                ],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=BROWSER_TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise PrintError("Making the PDF took too long. Please try again.") from exc
        except OSError as exc:
            raise PrintError(f"{name} could not be started ({exc}).") from exc
        # Some versions hand over to a second process and return at once.
        while not _finished(data := _read(target)):
            if done.returncode or time.monotonic() > deadline:
                raise PrintError(f"{name} could not make the PDF. Please try again.")
            time.sleep(0.2)
        return data
    finally:
        _remove(folder)


def _read(path):
    try:
        return path.read_bytes()
    except OSError:  # not there yet, or still being written
        return b""


def _finished(data):
    return data.startswith(b"%PDF") and data.rstrip().endswith(b"%%EOF")


def _remove(folder):
    """The browser may hold on to its files for a moment after it has finished."""
    for _ in range(20):
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return
        time.sleep(0.25)


def open_file(path):
    """Show the PDF, ready to print. Not being able to isn't an error: the
    page also says where the file is."""
    if os.environ.get("TREND_PERFORMANCE_REVIEW_DOWNLOADS"):  # tests
        return
    try:
        if sys.platform == "win32":
            os.startfile(path)
        else:
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen([opener, path], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass
