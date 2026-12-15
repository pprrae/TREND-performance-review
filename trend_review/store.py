"""Uploaded data, kept between runs, per user of the computer.

Lives in %LOCALAPPDATA%\\TREND-performance-review\\ on Windows and in
~/Library/Application Support/TREND-performance-review/ on a Mac - outside
the program's own folder, so upgrades never touch it. One file per upload
(employees.json, leave.json), so replacing one leaves the other alone. Evaluation rounds are
kept apart from both, in rounds\\ (see rounds.py).
"""

import datetime as dt
import json
import os
import sys
import tempfile

VERSION = 1
EMPLOYEES = "employees"
LEAVE = "leave"


class StoreError(Exception):
    """Saved data exists but can't be read."""


def data_dir():
    override = os.environ.get("TREND_PERFORMANCE_REVIEW_DATA")  # used by tests
    if override:
        return override
    if sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "TREND-performance-review")


def _path(kind):
    return os.path.join(data_dir(), f"{kind}.json")


def write_json(path, document):
    """Replace ``path``. The new file is written in full before it takes the
    old one's place, so a crash midway can't lose both."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    handle, temp_path = tempfile.mkstemp(dir=folder, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(document, stream, ensure_ascii=False)
        os.replace(temp_path, path)
    except BaseException:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise


def read_json(path):
    """The saved document, or None when the file doesn't exist."""
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise StoreError(str(exc)) from exc


def save(kind, content, file_name):
    """Replace the saved upload ``kind``."""
    write_json(_path(kind), {
        "version": VERSION,
        "file_name": file_name,
        "uploaded_at": dt.datetime.now().isoformat(timespec="seconds"),
        **content,
    })


def load(kind):
    """The saved upload, or None when nothing has been uploaded yet."""
    document = read_json(_path(kind))
    if document is None:
        return None
    if not isinstance(document, dict) or not isinstance(document.get("records"), list):
        raise StoreError("unexpected content")
    return document
