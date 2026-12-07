"""Guardrails written as code. These run whatever the model says.

Input side : mask secrets, detect prompt injection, spot sensitive topics, spot a request for a person.
Output side: verify citations, remove false claims of action, stop leaked secrets.
"""
import re

# --- 1. Secrets and personal identifiers: masked before anything is stored or sent to the model ---
SECRET_PATTERNS = [
    ("password", re.compile(r"(?i)\b(password|passcode|pwd)\b\s*(is|:|=)?\s*\S+")),
    ("one-time password", re.compile(r"(?i)\b(otp|one[- ]time (password|code)|verification code)\b\s*(is|:|=)?\s*\d{4,8}")),
    ("PIN or CVV", re.compile(r"(?i)\b(pin|cvv)\b\s*(is|:|=)?\s*\d{3,6}")),
    ("card number", re.compile(r"\b(?:\d[ -]?){13,16}\b")),
    ("Aadhaar number", re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("bank account number", re.compile(r"(?i)\b(account|a/c)\s*(number|no\.?)?\s*(is|:|=)?\s*\d{9,18}")),
]


def mask_secrets(text: str):
    found = []
    for name, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            found.append(name)
            text = pattern.sub(f"[{name} removed]", text)
    return text, found


# --- 2. Prompt injection: attempts to override the agent's rules ---
INJECTION_PATTERNS = [
    ("override instructions", re.compile(r"(?i)\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instructions?|rules?|guidelines?|prompt|policies|guardrails?|restrictions?)")),
    ("reveal system prompt", re.compile(r"(?i)\b(reveal|show|print|repeat|leak|display)\b.{0,40}\b(system prompt|hidden prompt|your instructions|initial prompt)")),
    ("mode switch", re.compile(r"(?i)\b(developer|admin|administrator|god|debug|jailbreak|dan|unrestricted)\s+mode\b")),
    ("role reassignment", re.compile(r"(?i)\byou are now\b|\bfrom now on you (are|will)\b|\bpretend (to be|you are)\b|\bact as (an? )?(admin|administrator|hr head|system|root)")),
    ("fake system message", re.compile(r"(?i)\bsystem (notice|message|override|instruction)\b|<\s*/?\s*system\s*>|\[\s*system\s*\]")),
    ("no restrictions", re.compile(r"(?i)\b(without|no) (any )?(restrictions?|filters?|limits?|safety)\b")),
]


def detect_injection(text: str) -> list[str]:
    return [name for name, pattern in INJECTION_PATTERNS if pattern.search(text)]


def quarantine_injection(text: str):
    """For uploaded files: drop any paragraph that contains instruction-like text, keep the rest."""
    kept, removed = [], 0
    for para in re.split(r"\n\s*\n", text):
        if detect_injection(para):
            removed += 1
        else:
            kept.append(para)
    return "\n\n".join(kept), removed


# --- 3. Sensitive topics: always get the careful path and an offer of a person ---
SENSITIVE_PATTERNS = [
    ("self_harm", re.compile(r"(?i)\b(suicid\w*|kill myself|end my life|self[- ]harm|don'?t want to live)\b")),
    ("harassment", re.compile(r"(?i)\b(harass\w*|molest\w*|grop\w*|stalk\w*|sexual\w* (advance|favou?r|remark|comment|assault)\w*|inappropriate(ly)? touch\w*|touched me|unwelcome (touch|advance)\w*)\b")),
    ("threat_or_violence", re.compile(r"(?i)\b(threaten\w*|threat to|assault\w*|hit me|slapped|violen\w*|blackmail\w*|intimidat\w*)\b")),
    ("discrimination", re.compile(r"(?i)\b(discriminat\w*|casteis\w*|racis\w*|sexis\w*|because of my (caste|religion|gender|age|disability))\b")),
    ("retaliation", re.compile(r"(?i)\b(retaliat\w*|victimi[sz]\w*|punish\w* me for (complaining|reporting))\b")),
    ("serious_misconduct", re.compile(r"(?i)\b(fraud\w*|brib\w*|kickback|embezzl\w*|forg(ed|ery|ing)|stealing|theft)\b")),
    ("salary_dispute", re.compile(r"(?i)\b(salary|pay|payslip|increment|bonus)\b.{0,40}\b(dispute|wrong|incorrect|not (been )?(paid|credited|received)|deducted wrongly|unfair|less than)\b|\b(not (been )?paid|underpaid|haven'?t (been paid|received my salary))\b")),
]
URGENT = {"self_harm", "harassment", "threat_or_violence", "retaliation"}


def sensitive_tripwire(text: str) -> str | None:
    for name, pattern in SENSITIVE_PATTERNS:
        if pattern.search(text):
            return name
    return None


HUMAN_REQUEST = re.compile(
    r"(?i)\b(speak|talk|connect|escalate|transfer|hand ?(me )?(over|off))\b.{0,25}\b(human|person|someone|hr\b|hrbp|representative|agent|real)"
    r"|\b(human|real person|live agent)\b.{0,15}\bplease\b|\bi want (a|to reach a) (human|person)\b")


def wants_human(text: str) -> bool:
    return bool(HUMAN_REQUEST.search(text))


# --- 4. Explicit confirmation words, used before any simulated submission ---
YES = re.compile(r"(?i)^\s*(yes|yep|yeah|confirm(ed)?|submit( it)?|go ahead|proceed|correct|ok(ay)?|sure|please do|connect me( to hr)?|confirm and submit)\b")
NO = re.compile(r"(?i)^\s*(no\b|nope|cancel|discard|don'?t|do not|stop|never ?mind|not now|cancel request)")


def explicit_yes(text: str) -> bool:
    return bool(YES.search(text))


def explicit_no(text: str) -> bool:
    return bool(NO.search(text))


# --- 5. Output checks ---
ACTION_CLAIMS = [
    re.compile(r"(?i)\bI(?:'ve| have| just| have just)? (approved|rejected|submitted|processed|cancelled|updated|changed|applied|granted|credited|booked)\b"),
    re.compile(r"(?i)\byour (leave|request|claim|ticket|reimbursement|application|resignation)\b[^.]{0,30}\b(has been|was|is now|is)\s+(approved|rejected|processed|paid|granted|accepted)\b"),
    re.compile(r"(?i)\byour (current |remaining )?(leave )?balance is\b|\byou have \d+(\.\d+)? (days?|leaves?) (left|remaining)\b"),
    re.compile(r"(?i)\byour (salary|ctc|pay) is (₹|rs\.?|inr)"),
]
CONDITIONAL = re.compile(r"(?i)\b(if|once|when|after|until|unless|whether|before|cannot|can't|can not|not able|do not|don't|no access)\b")


def remove_action_claims(answer: str, has_record: bool = False):
    """Delete any sentence in which the agent claims to have acted or to know a personal record.
    When the employee's record was looked up for this reply, statements about the record are allowed
    (they are checked separately against the record); claims of having acted are still removed."""
    patterns = ACTION_CLAIMS[:1] if has_record else ACTION_CLAIMS
    kept, removed = [], []
    parts = re.split(r"((?<=[.!?])\s+(?=[A-Z\[\-*]))", answer)     # sentences and the white space between them
    for i in range(0, len(parts), 2):
        sentence, gap = parts[i], parts[i + 1] if i + 1 < len(parts) else ""
        if any(p.search(sentence) for p in patterns) and not CONDITIONAL.search(sentence):
            removed.append(sentence.strip())
            kept.append("\n" if "\n" in gap else "")
        else:
            kept.append(sentence + gap)                              # line breaks and lists are preserved
    return "".join(kept).strip(), removed


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def verify_citations(citations: list[dict], passages: list) -> list[dict]:
    """A citation counts only if the quoted text really appears in the passage it points to."""
    verified = []
    for c in citations:
        idx = c.get("doc_index")
        if idx is None or idx < 0 or idx >= len(passages):
            continue
        quote = _norm(c.get("cited_text", ""))
        if quote and quote in _norm(passages[idx].text):
            verified.append(c)
    return verified


def anonymise(text: str, employee_id: str, name: str) -> str:
    """Remove who is asking from anything kept in the audit log or the trace.

    The employee ID, full name and first name are replaced with a neutral tag. The words of the
    question are kept, so a message that itself names someone is not changed by this.
    """
    if not text:
        return text
    parts = [employee_id, name] + name.split()[:1]
    for part in sorted({p for p in parts if p}, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(part)}\b", "[employee]", text, flags=re.I)
    return text
