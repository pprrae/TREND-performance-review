# TREND Performance Review

A desktop tool to help evaluate employees. It combines the HR employee export
with the leave details export and keeps the result between runs.

| Page | What it does |
| --- | --- |
| **Employee details** | Upload the two Excel files and see the combined table |
| **Evaluation** | Rate employees 1-5, see combined results, exchange files with other evaluators |
| **Bonus** | Bonus per employee, from the bonus months of their grade |
| **Payroll** | Next year's salary per employee, from the % increase of their grade |
| **Config** | Evaluation round, criteria weights, who evaluates whom, bonus months, payroll percentages |

## Run from source

First time only:

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-build.txt
```

Then double-click `run.bat`.

On a Mac (Terminal, in the project folder):

```
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python launcher.py
```

## Employee details

| Table column | Source file | Excel column |
| --- | --- | --- |
| Employee Code | employee | รหัสพนักงาน |
| Name | employee | ชื่อ, under ชื่อภาษาหลัก |
| Surname | employee | นามสกุล, under ชื่อภาษาหลัก |
| Department | employee | แผนก |
| Level | employee | ระดับตำแหน่ง |
| Year of Service | employee | อายุงาน, shown as written in the file |
| Salary | employee | เงินเดือน |
| Sick Leave, Business Leave, Leave without pay | leave details | total of ลา (วัน), grouped by ประเภท |

The files are matched on รหัสพนักงาน (employee) and รหัส (leave details), as
text: `0012` and `12` are different employees.

### Rules

- **Only approved leave counts.** A request is approved when วันที่อนุมัติ
  holds a date. The export has no status column, so a *rejected* request that
  also has a date there would be counted.
- **People who have left are hidden** from the day after วันทำงานวันสุดท้าย.
  This is checked every time the table is shown.
- **Leave types** are recognised by these words, ignoring case and spaces.
  The first match wins, so ลากิจไม่รับค่าจ้าง is Leave without pay.

  | Column | Words |
  | --- | --- |
  | Leave without pay | without pay, unpaid, ไม่รับค่าจ้าง, ไม่ได้รับค่าจ้าง, ไม่รับเงิน |
  | Sick Leave | sick leave, ลาป่วย |
  | Business Leave | business leave, ลากิจ |

  To add a wording, edit `_KEYWORDS` in `trend_review\leave.py`. Saved data
  picks it up without uploading again.
- **Salaries are hidden** until "Show salaries" is switched on, and hidden again
  each time the program opens. This only keeps them off the screen: there is no
  password. The Bonus and Payroll pages do the same. They are never put in the files sent to
  evaluators. An employee
  file without a เงินเดือน column can still be uploaded; salaries are then blank.
- Anything left out (other leave types, unapproved requests, unknown codes,
  unreadable day counts) is listed under the table.

## Evaluation

### Setting up (HR, on the Config page)

1. **Criteria weights**: one table per level. Each must total 100%. A
   criterion set to 0% doesn't have to be rated.
2. **Evaluators**: add the names, then choose up to 3 evaluators and their
   weights (total 100%) for each employee. "Fill in many employees at once"
   does a whole department or level.

Only Manager, Senior Staff, Staff and Operation have criteria. Other levels
(TOP Management, or no level) are listed but not evaluated.

### Scoring

Choose the evaluator and department, then type 1-5. Every rating is saved
straight away. Under each table is a comment box per employee, saved when you
click outside it. Results shows all evaluators' comments together.

The Department list shows how many of its employees this evaluator has
finished. "Still to rate", under each table, gives the numbers of the criteria
left to rate, in orange once an employee has been started. What 5, 3 and 1 mean
for each criterion folds out above each table. Leave days and Year of Service are
listed under the table. Rounds closed, and setup files made, before Year of
Service was added show a dash.

| | |
| --- | --- |
| Evaluator's score | sum of rating x criterion weight, once every criterion is rated |
| Final score | the evaluators' scores averaged by evaluator weight |
| Grade | A from 4.50, B from 3.50, C from 2.50, D from 1.50, otherwise E |

Until all evaluators have finished, the final score uses only those who have;
"Evaluators done" shows how many. Orange cells in Results mean evaluators were
2 or more apart on that criterion.

### Printing

Results > **Print one page per employee** saves a PDF in Downloads, for one
employee or everyone with a score in the department, and opens it. It shows the
combined ratings, final score, grade, leave, comments and signature lines, but
never the salary. Evaluators' names and their own ratings are only included if
ticked. Results that can still change are marked "Not final". Long comments are
made smaller to fit; only very long ones run on to a second page.

The PDF is made by Microsoft Edge, which is part of Windows, or by Google
Chrome if Edge is missing. A Mac needs one of the two installed. Evaluators' PCs
don't have this section, as they only hold their own ratings.

### Summary

- **Everyone**: the number of employees per grade, and all of them in one
  table, best score first.
- **Evaluators**: shown when there are two or more. Averages can differ simply
  because evaluators score different people. "Compared with others" only uses
  employees another evaluator has also finished: +0.50 means this evaluator gave
  the same people half a point more, on average, than the others did.

There are no passwords: anyone using the PC can open any evaluator's ratings.

### Several evaluators

**On one PC:** take turns, choosing your own name under Evaluator.

**On separate PCs:** every PC needs this program, all in the same version.

1. HR: Evaluation > Share files > **Create setup files**. One file per
   evaluator appears in Downloads. Send each to its evaluator.
2. Evaluator: install and open the program, then Evaluation > Share files >
   upload the setup file (don't double-click it). Score and comment, then
   **Create score file** and send it back. No employee file is needed.
3. HR: Evaluation > Share files > import the score files.

Importing replaces that evaluator's earlier ratings and comments, after asking. Both ways can
be mixed. The files aren't encrypted, so send them privately.

### Rounds

Ratings belong to a round, e.g. "2026". **Start a new round** in Config closes
the current one for good: its results, weights, employee list, salaries, bonus
months, payroll percentages and adjustments are frozen and stay visible under
Results, Summary, Bonus and Payroll. The new round starts with the same weights,
evaluators, bonus months and percentages, but without adjustments.

**Clear this setup** in Config is for a round that was only a test, or that was
set up by accident on an evaluator's PC: a setup file from HR can't be opened
while the PC has evaluators of its own. After asking, it removes the round's
evaluators, ratings, comments and adjustments. Its weights, bonus months and
percentages, the employee files and closed rounds stay. Scores for setup files
already sent can't be imported afterwards.

**Stop using HR's setup** is shown in Config on an evaluator's PC instead. It is for
a PC that should do HR's work from now on. After asking, it takes HR's round with its
employees, ratings and comments off this PC, so create and send the score file first.
Config can then be changed, starting from HR's weights and without evaluators. This
is a separate round: score files for HR's round can't be imported into it. To move
HR's work to another PC in the middle of a round, copy HR's whole data folder there
instead, with the program closed on both PCs, and stop using the old one. That folder
contains salaries.

The cleared round is kept in `cleared rounds\` in the data folder (see Saved data).
To bring it back, close the program, take the newest file out of `rounds\`, and
move the cleared one in there without renaming it.

## Bonus and Payroll

| Page | Calculation | Starting values |
| --- | --- | --- |
| Bonus | (bonus months x salary) + adjust = result | A 2.5, B 2, C 1, D 0.5, E 0 |
| Payroll | (% x salary) + adjust = result; salary + result = new salary | A 8%, B 5%, C 3%, D 1%, E 0% |

Amounts are rounded to 2 decimals. Nothing is taken off for unpaid leave or a
short time in the company. The months and percentages are at the bottom of
Config; they are the same for every level and department, and apply to the open
round and those after it.

- Salaries and the calculated amounts are hidden until the switch above the
  table is turned on.
- **Adjust** can be typed in while the round is open: a positive amount adds, a
  negative one reduces. It is saved straight away, per employee and round, and
  separately for Bonus and Payroll. A result below 0 gives a warning.
- The result is blank, never 0, for anyone without a score, a salary, or criteria
  for their level, even with an adjustment. They are listed under the table.
- "Not final" means some of the employee's evaluators aren't done, so the grade
  can still change. These employees are included in the totals.
- **Save as Excel** puts the table in Downloads, salaries included.
- An open round uses the salaries of the current employee file. A closed one
  uses those kept when it was closed. Rounds closed before a page was added
  can't show anything on it.
- **Payroll doesn't change the employee file.** Before uploading one that already
  has the new salaries, save the result as Excel or close the round; otherwise
  the increase is added a second time.

Evaluators' PCs don't show these pages' figures.

## Saved data

Each upload replaces what was saved from that file only; the other file's data
stays. A file that can't be read changes nothing.

Data is in `%LOCALAPPDATA%\TREND-performance-review\` on Windows and in
`~/Library/Application Support/TREND-performance-review/` on a Mac
(`employees.json`, `leave.json`, and one file per evaluation round in
`rounds\`), separately for each user of the computer. Uploading new files never changes ratings or comments: they
are kept by employee code. Someone missing from a new file is hidden, and comes
back with their ratings if a later file has them. If an employee's *code*
changes, the program sees a new person. **Copy this folder
to back up the evaluations.** It survives upgrades **and
uninstalling**: delete that folder to remove it. Only the columns above, the
last working day and the approval state are stored from the uploads. Salaries are
saved unencrypted in `employees.json`, and in the file of each closed round. Passwords, ID numbers, bank accounts and
leave reasons in the exports are never saved.

## Releasing an update

1. Change the code and try it with `run.bat`.
2. Double-click `build.bat`. It runs the tests, then builds the app and the
   installer.
3. Send colleagues `dist\installer\TREND Performance Review Setup.exe`. It
   upgrades their copy in place and keeps their data.

Notes for colleagues:

- No admin rights needed.
- The setup isn't code-signed, so Windows shows "Windows protected your PC":
  click **More info → Run anyway**.
- Send the setup file, **not a zip of the app folder**. Windows marks files
  extracted from a downloaded zip, and the app then refuses to start.

### Updating the libraries

`constraints.txt` fixes the exact version of every library, so `build.bat` and
GitHub build with the same ones. Nothing updates by itself. To update one:

1. Change its number in `constraints.txt`. If pip then reports a conflict,
   change the library it names too.
2. Run `build.bat`. It installs the new version and runs the tests.
3. Try the program, commit `constraints.txt`, and run the GitHub build for the
   Mac, whose own libraries can't be tried on Windows.

The Python version is set in `.github/workflows/build.yml` (3.13.1). Keep it the
same as the one in `.venv`.

### Building on GitHub (Windows and Mac)

A Mac app can only be built on a Mac, so GitHub builds it, on its own
computers, with `.github/workflows/build.yml`:

- **Test build:** on GitHub, open the repository's **Actions** tab →
  **Build installers** → **Run workflow**, and choose both, windows or mac.
  After a few minutes the files are at the bottom of that run's page
  (`windows-installer`, `mac-app`, each as a zip), for 7 days.
- **Release:** tag the version and push the tag:

  ```
  git tag v1.3
  git push origin v1.3
  ```

  This builds both and puts them on a permanent **Releases** page for `v1.3`.
  Send colleagues that page's link.

Every build starts on a clean machine and runs the tests first. `build.bat`
still works on your own PC as before.

Notes for Mac colleagues:

- The Mac build is for Macs with an Apple chip (M1 or newer).
- Open the `.dmg` and drag the app onto **Applications**. To remove it, drag
  it from Applications to the Trash.
- The app isn't signed by an Apple developer, so the first time macOS says it
  can't check the app: click **Done**, then open **System Settings → Privacy &
  Security**, scroll down and click **Open Anyway** next to TREND Performance
  Review. After that it opens normally.
- If macOS instead says the app "is damaged", run this once in Terminal, then
  open the app again:
  `xattr -dr com.apple.quarantine "/Applications/TREND Performance Review.app"`

## Files

- `app.py` - page router, the file Streamlit runs
- `launcher.py` - desktop window; starts Streamlit in the background
- `trend_review/loader.py` - reads the two Excel exports
- `trend_review/leave.py` - leave types, totals, the combined table
- `trend_review/store.py` - saved uploads, and safe file writing
- `trend_review/criteria.py` - levels, criteria, default weights, grades
- `trend_review/scoring.py` - scores, grades, combining evaluators
- `trend_review/rounds.py` - evaluation rounds, ratings and comments
- `trend_review/share.py` - setup and score files
- `trend_review/pay.py` - bonus and payroll calculation, and their Excel files
- `trend_review/page_employee.py`, `page_evaluation.py`, `page_config.py` - the pages
- `trend_review/page_pay.py` - the Bonus and Payroll pages, which share their code
- `build_exe.py`, `installer.iss`, `build.bat` - packaging
- `requirements.txt`, `requirements-build.txt`, `constraints.txt` - libraries, and their exact versions
- `.github/workflows/build.yml` - builds the Windows and Mac installers on GitHub
- `tests/` - automated tests, using made-up data
