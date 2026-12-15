"""Desktop entrypoint used both for local testing and the packaged .exe.

Runs app.py's Streamlit server in a worker process and shows it in a
pywebview window instead of a browser tab. The window opens straight away on
a built-in loading screen and switches to the app once the server answers,
so there's never a long stretch of nothing (or a blank white window) while
Streamlit starts. It also picks a free port on its own, so it doesn't
collide with anything already listening on 8501.

Run directly with plain Python too: ``python launcher.py``.
"""

import multiprocessing
import os
import socket
import sys
import threading
import time
import urllib.request

import webview

APP_TITLE = "TREND Performance Review"

# A slow PC, or antivirus scanning ~3,100 freshly installed files on first
# launch, can take far longer than a warm start - be generous.
STARTUP_TIMEOUT_S = 90

LOADING_HTML = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
  html, body { height: 100%; margin: 0; background: #fff; }
  body { display: flex; align-items: center; justify-content: center;
         font-family: "Segoe UI", -apple-system, sans-serif; color: #31333f; }
  .box { text-align: center; }
  h1 { font-size: 22px; font-weight: 600; margin: 0 0 24px; }
  .spinner { width: 44px; height: 44px; margin: 0 auto 20px;
             border: 4px solid #f0f2f6; border-top-color: #ff4b4b;
             border-radius: 50%; animation: spin 0.9s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  p { margin: 0; font-size: 14px; color: #808495; }
  #error { display: none; max-width: 420px; color: #c62828; font-size: 14px; }
</style></head><body><div class="box">
  <h1>TREND Performance Review</h1>
  <div id="loading">
    <div class="spinner"></div>
    <p>Starting&hellip; this can take up to a minute the first time.</p>
  </div>
  <p id="error">Couldn't start. Close this window and try again.
    If it keeps happening, restart the PC.</p>
</div></body></html>
"""

SHOW_ERROR_JS = (
    "document.getElementById('loading').style.display='none';"
    "document.getElementById('error').style.display='block';"
)


def _app_script_path():
    """Folder holding app.py at runtime: sys._MEIPASS when frozen by
    PyInstaller, otherwise this script's own folder."""
    if getattr(sys, "frozen", False):
        base_dir = sys._MEIPASS  # type: ignore[attr-defined]
    else:
        base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_dir, "app.py")


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _run_streamlit(script_path, port):
    """Worker process body. Streamlit is imported here, not at module level,
    so the window process doesn't spend seconds importing it before it can
    show anything."""
    from streamlit.web import cli as stcli

    sys.argv = [
        "streamlit", "run", script_path,
        "--server.address=localhost",
        f"--server.port={port}",
        "--server.headless=true",
        "--global.developmentMode=false",
        # Opens light; colleagues can still switch via the app's Settings.
        "--theme.base=light",
        # Hides Streamlit's developer options (Deploy button).
        "--client.toolbarMode=viewer",
    ]
    stcli.main()


def _wait_then_load(window, port, worker):
    """Runs on pywebview's background thread once the window is up."""
    # 127.0.0.1 rather than localhost: localhost tries IPv6 first, which
    # Streamlit isn't listening on, and every poll would wait on that.
    health = f"http://127.0.0.1:{port}/_stcore/health"
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while time.monotonic() < deadline and worker.is_alive():
        try:
            with urllib.request.urlopen(health, timeout=2) as response:
                if response.status == 200:
                    window.load_url(f"http://localhost:{port}")
                    return
        except OSError:
            pass
        time.sleep(0.2)
    try:
        window.evaluate_js(SHOW_ERROR_JS)
    except Exception:
        pass  # The window was closed while we waited - nothing to show.


def _force_exit_later(worker):
    """pywebview never leaves its message loop if the window is closed while
    WebView2 is still starting (its shutdown step fails first), leaving the
    app and the Streamlit worker running with no window. Give the normal
    shutdown a few seconds, then end both regardless."""
    def force():
        time.sleep(5)
        worker.terminate()
        os._exit(0)

    threading.Thread(target=force, daemon=True).start()


def main():
    # Must run first: in the frozen exe, the worker is this same exe started
    # again, and this is what turns that launch into the worker.
    multiprocessing.freeze_support()

    script_path = _app_script_path()
    if not os.path.exists(script_path):
        raise SystemExit(f"app.py not found at {script_path}")

    port = _free_port()
    # Started before the window so the server boots while the window opens.
    worker = multiprocessing.Process(
        target=_run_streamlit, args=(script_path, port)
    )
    worker.start()
    try:
        window = webview.create_window(
            APP_TITLE, html=LOADING_HTML, width=1200, height=850,
            maximized=True,  # the table is wide
        )
        window.events.closed += lambda: _force_exit_later(worker)
        webview.start(_wait_then_load, (window, port, worker))
    finally:
        worker.terminate()
        worker.join()


if __name__ == "__main__":
    main()
