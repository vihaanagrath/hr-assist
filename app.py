"""HR Assist - start it with  ./run.sh

Two pages:
  /          the employee's view: a chat with HR Assist            (ui/employee.py)
  /backend   how it works: the workflow canvas, data and tests     (ui/backend.py)
"""
import faulthandler
import hmac
import os
import sys
import time

os.environ.setdefault("TZ", "Asia/Kolkata")   # hosts run on UTC; the fictional company is in India
if hasattr(time, "tzset"):
    time.tzset()
faulthandler.enable(file=sys.stderr)      # if a native library crashes, print where, so the host's log shows it

import streamlit as st

st.set_page_config(page_title="HR Assist | MyZenvora", page_icon=":material/support_agent:", layout="wide")

# When hosted, the key and the access code come from the host's secrets box rather than a .env file.
try:
    for name in ("ANTHROPIC_API_KEY", "APP_ACCESS_CODE", "HR_ASSIST_MODEL", "MAX_MESSAGES_PER_VISIT"):
        if name in st.secrets and not os.getenv(name):
            os.environ[name] = str(st.secrets[name])
except Exception:      # no secrets file: running on a laptop with .env
    pass

from hr_assist import config  # noqa: E402  (imported after the secrets are in place; also loads .env)


def access_gate():
    """A shared access code, so that a public link cannot be used by strangers to spend the API credit."""
    code = os.getenv("APP_ACCESS_CODE", "")
    if not code or st.session_state.get("unlocked"):
        return
    _, mid, _ = st.columns([1, 1.2, 1])
    with mid:
        st.markdown("## HR Assist")
        st.caption("Prototype HR helpdesk for the fictional Zenvora Technologies. Enter the access code you were given.")
        with st.form("gate"):
            typed = st.text_input("Access code", type="password")
            if st.form_submit_button("Open", type="primary"):
                if hmac.compare_digest(typed.strip(), code):
                    st.session_state.unlocked = True
                    st.rerun()
                st.error("That code is not right.")
    st.stop()


access_gate()

pages = [
    st.Page("ui/employee.py", title="HR Assist", icon=":material/chat:", default=True),
    st.Page("ui/backend.py", title="Backend", icon=":material/account_tree:", url_path="backend"),
]
st.navigation(pages, position="hidden").run()
