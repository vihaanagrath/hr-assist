"""All settings in one place. Change a value here and the whole app follows."""
import os
from pathlib import Path

try:  # read ANTHROPIC_API_KEY from a local .env file if one exists
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

ROOT = Path(__file__).resolve().parent.parent
KB_DIR = ROOT / "knowledge_base"            # the 14 approved policy and guide documents
FIXTURE_DIR = ROOT / "test_fixtures"        # stale / conflicting documents used only for testing
DATA_DIR = ROOT / "data"                    # everything the app generates


def kb_fingerprint() -> str:
    """A short code that changes whenever any policy or fixture file changes."""
    import hashlib
    h = hashlib.sha256()
    for f in sorted(KB_DIR.glob("*.md")) + sorted(FIXTURE_DIR.rglob("*.md")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:10]


# Each version of the knowledge base gets its own index folder, named after its fingerprint. A changed
# policy is therefore indexed into a new folder: a running app never deletes the index it has open.
def chroma_dir() -> Path:          # vector store files
    return DATA_DIR / f"chroma_{kb_fingerprint()}"


def chunks_file() -> Path:         # the chunks, readable by humans; written last, so it also marks a finished index
    return DATA_DIR / f"chunks_{kb_fingerprint()}.json"


DB_PATH = Path(os.getenv("HR_ASSIST_DB", DATA_DIR / "hr_assist.db"))         # simulated tickets, handoffs, audit log
OUTPUT_DIR = ROOT / "outputs"
# The mock HR system of record (CSV files). Live data: read on every question, never embedded or indexed.
HRIS_DIR = Path(os.getenv("HR_ASSIST_HRIS", ROOT / "hris_data"))

# --- Models -----------------------------------------------------------------
CLAUDE_MODEL = os.getenv("HR_ASSIST_MODEL", "claude-haiku-5-5")
ROUTER_EFFORT = "low"        # the router only classifies, so low effort is enough
ANSWER_EFFORT = "medium"
EMBED_MODEL = "BAAI/bge-small-en-v1.5"     # runs locally, 384 dimensions, no key needed

# --- Retrieval ---------------------------------------------------------------
CANDIDATES = 12     # how many results each search method returns before fusion
TOP_K = 6           # how many passages are finally given to the model
RRF_K = 60          # constant in reciprocal rank fusion
MIN_DENSE_SIM = 0.55   # below this cosine similarity the best match is treated as "no reliable source"

# --- When a query goes to HR -------------------------------------------------
# The agent handles everything it can on its own. A query reaches a person only at level 3.
ESCALATION_LEVELS = {
    1: ("Handled by the agent, nothing goes to HR",
        "Policy questions with a source, the employee's own leave, attendance and claim records, preparing a "
        "request, declines (out of scope, another employee's data, payslips), and questions that are not close "
        "to anything in the policy library."),
    2: ("Offered, the employee decides",
        "Sensitive matters (harassment, discrimination, threats, misconduct, pay disputes), HR questions where "
        "the policies are silent or two sources disagree, and a request for a person that came with a question "
        "the agent has already answered."),
    3: ("Raised to HR",
        "The employee says yes to an offer, asks for a person with nothing the agent can answer, or asks for a "
        "person on a sensitive matter or one the policies do not settle."),
}

# --- Limits ------------------------------------------------------------------
MAX_MESSAGE_CHARS = 4000
MAX_UPLOAD_CHARS = 12000
HISTORY_TURNS = 6

# --- Simulated login ---------------------------------------------------------
# There is no real HR system. These fictional profiles are the simulated sign-in.
# Their leave, attendance and claim records live in the mock HR system (hris_data/*.csv), not here.
EMPLOYEES = {
    "E1001": {"name": "Aarav Mehta", "role": "employee", "band": "Band A", "grade": "L2",
              "office": "Bengaluru", "status": "Confirmed", "department": "Delivery"},
    "E1002": {"name": "Sneha Kulkarni", "role": "employee", "band": "Band A", "grade": "L1",
              "office": "Pune", "status": "On probation (joined 40 days ago)", "department": "Quality Engineering"},
    "E1003": {"name": "Rohan Iyer", "role": "employee", "band": "Band B", "grade": "L5",
              "office": "Bengaluru", "status": "Confirmed", "department": "Delivery"},
    "E1004": {"name": "Imran Shaikh", "role": "employee", "band": "Band A", "grade": "L3",
              "office": "Pune", "status": "Confirmed", "department": "Managed Services"},
    "H9001": {"name": "Priya Nair", "role": "hr", "band": "Band B", "grade": "L4",
              "office": "Bengaluru", "status": "Confirmed", "department": "Human Resources"},
}


def has_claude_credentials() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))
