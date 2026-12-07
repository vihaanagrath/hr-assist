"""Things both pages share: the agent, and the demo settings (kept in a small file so that the
employee page and the Backend page stay in step even when they are open in two browser tabs)."""
import json

import streamlit as st

from hr_assist import config
from hr_assist.pipeline import HRAssist

SETTINGS_FILE = config.DATA_DIR / "settings.json"
DEFAULTS = {"offline": False, "current_only": True, "include_fixtures": False}


def _kb_fingerprint() -> str:
    """Changes whenever any policy or fixture file changes, so an old index is never served."""
    import hashlib
    h = hashlib.sha256()
    for f in sorted(config.KB_DIR.glob("*.md")) + sorted(config.FIXTURE_DIR.rglob("*.md")):
        h.update(f.name.encode()); h.update(f.read_bytes())
    return h.hexdigest()


@st.cache_resource(show_spinner="Getting HR Assist ready (the first start takes about a minute)...")
def get_agent(force_offline: bool):
    stamp, mark = _kb_fingerprint(), config.DATA_DIR / "kb_fingerprint.txt"
    stale = not mark.exists() or mark.read_text() != stamp
    if stale or not config.CHUNKS_FILE.exists() or not config.CHROMA_DIR.exists():
        from hr_assist.index import build_index      # first start, or a policy file changed: rebuild the policy index
        print("[startup] building the policy index...", flush=True)
        print("[startup] index built:", build_index(), flush=True)
        mark.write_text(stamp)
    print("[startup] loading the agent...", flush=True)
    agent = HRAssist(force_offline=force_offline)
    print("[startup] ready.", flush=True)
    return agent


def message_allowed() -> bool:
    """A simple cap per visit, so one visitor cannot run up the bill. Off unless MAX_MESSAGES_PER_VISIT is set."""
    import os
    limit = int(os.getenv("MAX_MESSAGES_PER_VISIT", "0") or 0)
    used = st.session_state.get("messages_sent", 0)
    if limit and used >= limit:
        return False
    st.session_state.messages_sent = used + 1
    return True


def load_settings() -> dict:
    try:
        saved = json.loads(SETTINGS_FILE.read_text())
    except (OSError, ValueError):
        saved = {}
    s = {**DEFAULTS, **saved}
    if not config.has_claude_credentials():
        s["offline"] = True
    return s


def save_settings(**changes):
    config.DATA_DIR.mkdir(exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps({**load_settings(), **changes}))
