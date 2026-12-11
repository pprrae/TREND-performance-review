"""TREND Performance Review: page router, and the file Streamlit runs.

Pages are declared as callables rather than files in a pages\\ folder: the
packaged .exe runs app.py from a PyInstaller bundle, where Streamlit's
directory-based page discovery doesn't apply, but the trend_review package is
always importable.
"""

import streamlit as st

from trend_review import page_config, page_employee, page_evaluation, page_pay

st.set_page_config(page_title="TREND Performance Review", page_icon="📊", layout="wide")

# url_path is explicit because most page functions are called render(), and
# Streamlit would otherwise infer the same pathname for each and refuse.
pages = [
    st.Page(
        page_employee.render,
        title="Employee details",
        icon="👥",
        url_path="employee-details",
        default=True,
    ),
    st.Page(
        page_evaluation.render,
        title="Evaluation",
        icon="📝",
        url_path="evaluation",
    ),
    st.Page(
        page_pay.render_bonus,
        title="Bonus",
        icon="💰",
        url_path="bonus",
    ),
    st.Page(
        page_pay.render_payroll,
        title="Payroll",
        icon="💵",
        url_path="payroll",
    ),
    st.Page(
        page_config.render,
        title="Config",
        icon="⚙️",
        url_path="config",
    ),
]

st.navigation(pages).run()
