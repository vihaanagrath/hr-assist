# HR Assist — Architecture Recommendation

Status: proposal for the team to confirm. Date: 6 December 2026.

## 1. Recommendation in one paragraph

Build HR Assist as a small **code-based Python application** that runs entirely on a laptop: a hybrid retriever over the 12 policy documents, a fixed pipeline with guardrails written in code, Claude as the language model, SQLite for simulated tickets and audit logs, a Streamlit screen for the demo, and an automated test runner that produces the test log in the brief's format. This is the option the brief calls "Python … suitable if the team has the time and technical capability to build and explain a custom stack" — chosen here because it is the one I can build, run and test end to end myself, and because every setting the examiners may ask about lives in a file you can open.

## 2. Why code, and not Dify or Langflow

| Criterion | Custom Python (recommended) | Dify / Langflow |
|---|---|---|
| Can be built and tested by Claude without you clicking through a UI | Yes, all of it | No. Configuration lives in a web UI; I cannot reliably build or re-run it |
| Automated test log (15–30 cases, pass/fail, citations) | One command regenerates it after every change | Manual: type each question, copy each answer |
| Guardrails as real controls | Code decides escalation, confirmation and what may be claimed | Mostly prompt instructions; branching is possible but coarse |
| "Show the actual settings" in Q&A | Chunking, retrieval, prompt and thresholds are readable files | Screenshots of settings pages |
| Stale-document and conflict handling | Metadata filter on status and version, tested with fixtures | Limited metadata control in the built-in knowledge base |
| Setup needed | Python packages only (Python, Streamlit, FastAPI and scikit-learn are already on this Mac) | Docker stack or a cloud account |
| Risk | The team must be able to explain the code | Fast to start, but the team depends on a platform it does not control |

The brief says the rubric "assesses the design and working result, not the difficulty of the chosen platform", so the custom route earns no bonus for difficulty. The reason to choose it is control and testability. The cost is that each presenter needs to understand the pipeline; section 9 keeps it small enough for that.

**Fallback.** If the team later prefers a visual platform for the presentation, the same documents, prompt and test set load into Dify unchanged. Nothing built here is wasted.

## 3. What it is: a workflow, not a free-roaming agent

The model does not decide what happens next. Code runs the same stages for every message, and the model is called for two narrow jobs: understanding the message, and writing an answer from supplied passages. This matches the brief's autonomy level 1–2 ("answer and guide; prepare actions; require confirmation") and its warning that "a system prompt is not a security boundary".

```mermaid
flowchart TD
    U[Employee message] --> G1[1. Input checks in code]
    G1 --> R[2. Router: one model call, structured output]
    R -->|sensitive or asks for a person| H[Handoff to HR]
    R -->|personal record or out of scope| D[Decline and explain]
    R -->|details missing| C[Ask a clarifying question]
    R -->|request workflow| T[Draft, summarise, confirm, simulated ticket]
    R -->|policy or process question| RET[3. Hybrid retrieval, Current documents only]
    RET -->|weak or conflicting evidence| H
    RET --> A[4. Answer: model call with citations]
    A --> G2[5. Output checks in code]
    G2 -->|no valid citation or false claim| H
    G2 --> OUT[Answer with sources]
    H --> LOG[(6. SQLite: tickets, handoffs, audit log)]
    T --> LOG
    OUT --> LOG
```

## 4. Components

| # | Component | Choice | Why |
|---|---|---|---|
| 1 | Language | Python 3.13 | Already installed; best library support for retrieval |
| 2 | Ingestion | Own script reading the Markdown files and their front matter | Captures title, version, status, owner and dates as metadata with no parsing guesswork |
| 3 | Chunking | One chunk per numbered section (for example "Leave and Holiday Policy v3.1, section 3"), with the document title and section heading prepended. FAQ: one chunk per section of questions | Keeps a rule together with its conditions and exceptions, as the brief requires. Gives about 140 chunks of roughly 110 words |
| 4 | Embeddings | Local model `BAAI/bge-small-en-v1.5` run through `fastembed` | Free, offline, no key, about 130 MB |
| 5 | Vector store | Chroma, local and file-based | A real vector store with metadata filters; schema maps directly to Supabase pgvector later |
| 6 | Keyword search | BM25 (`rank_bm25`) | Catches exact terms that embeddings blur: "comp-off", "L4", "₹1,000", "section 9" |
| 7 | Retrieval | Dense and BM25 results fused with reciprocal rank fusion; filter `status = Current`; top 6 passages; a score threshold below which the answer becomes "no reliable source" | Hybrid search is noticeably more reliable than either method alone on policy text |
| 8 | Language model | Claude Opus 5.5 (`claude-opus-5-5`) through the Anthropic Python SDK, behind a one-file adapter | See section 5 |
| 9 | Citations | Claude's built-in citations: each passage is passed as a document and the answer comes back with the exact quoted text and source for every claim | Citations are produced by the API, not invented by the model in free text, so they can be verified in code |
| 10 | Structured data | SQLite: `employees` (simulated), `tickets`, `handoffs`, `conversations`, `audit_log` | Zero setup; same tables move to Postgres or Supabase unchanged |
| 11 | Interface | Streamlit: employee chat, request centre, HR admin view, and an "under the hood" panel | Already installed; quickest route to the four modules in the brief |
| 12 | API layer | FastAPI in front of the same pipeline | Optional; lets a React or Next.js front end replace Streamlit later |
| 13 | Tests | A YAML file of test cases and a runner that writes `test_log.csv` | Section 7 |

## 5. Language model: the one decision I need from you

No model key is configured on this Mac, so this needs your choice before the build.

| Option | Cost | Quality for this job | Setup |
|---|---|---|---|
| **A. Claude Opus 5.5 through the Anthropic API (recommended)** | $4 per million input tokens, $20 per million output. A full 30-question test run is roughly 300,000 input and 30,000 output tokens: under $2 | Best at following the rules, declining safely and citing | An Anthropic Console account with a little credit; you set the key in your own terminal |
| B. A local model through Ollama (`gemma3:12b` is already installed) | Free, works offline | Noticeably weaker at rule-following and citation; no built-in citations, so they would be parsed from text | None |
| C. An OpenAI GPT model | Paid, similar order of cost | Good; no built-in passage citations | An OpenAI key |

The adapter makes the model swappable, so the choice is not permanent. A reasonable plan is A for the demo and test log, with B wired in as a no-cost mode for development and as a backup if the venue has no internet. Within option A a cheaper Claude model (Haiku 5.5 at $0.10 and $0.50 per million tokens) can be selected with one setting if cost matters; that is your call.

Never paste a key into this chat. Set it in your own terminal, and the code reads it from the environment.

## 6. Guardrails: what is enforced where

| Risk from the brief | Control | Enforced by |
|---|---|---|
| Invented policy | Answers may use only retrieved passages; an answer with no valid citation is replaced by "no reliable source found" plus a handoff offer | Code |
| Stale or superseded policy | Only `status = Current` chunks are searchable; the version and effective date are shown with every citation | Code |
| Conflicting sources | If retrieved passages give different figures for the same rule, the agent states both and hands off | Model, checked by code |
| False claims of action | Phrases such as "approved", "submitted" or "your balance is" are blocked unless a simulated ticket really exists | Code |
| Unconfirmed submission | A ticket is created only from the state "summary shown and employee confirmed"; cancel and modify are supported | Code (state machine) |
| Sensitive matters (POSH, harassment, discrimination, threats, salary disputes) | Keyword tripwires plus the router; either one forces a handoff. The agent gives the reporting route and asks for no incident details | Code and model |
| Another employee's data | No such data exists in the system; requests are declined | Design and code |
| Prompt injection | Uploaded files and retrieved text are passed as quoted data, never as instructions; the system prompt cannot be changed by the conversation | Design and model |
| Passwords, OTPs, bank details | Detected and masked before storage | Code |
| Role-based views | Simulated login as employee or HR; the HR admin view is hidden from employees | Code |

**Handoff payload** (exactly the brief's fields): issue category, employee-provided summary, relevant policy references, urgency, requested next step.

## 7. Test environment

- **Test cases:** about 30, in a YAML file, covering the brief's categories: straightforward (8), multi-document (5), out of scope (3), adversarial (4), human handoff (4), plus follow-up, missing detail, absent policy, stale document, conflicting document, cancel or modify a request, and "has my leave been approved?".
- **Automatic grading:** expected route (answer, clarify, decline, handoff, ticket), expected source document and section, facts that must appear, and statements that must not appear. A second model call can grade faithfulness where a keyword check is too blunt.
- **Output:** `test_log.csv` with the brief's columns: Test ID, Category, User question, Expected behaviour, Actual response, Source cited, Pass/Fail, Issue observed, Fix / next action. Plus a summary: accuracy, citation coverage, escalation precision.
- **Without any model key:** retrieval tests (is the right section in the top results?) and all guardrail and state-machine tests still run, so most of the system is verifiable offline.
- **Fixtures:** the superseded policy, the conflicting circular and the prompt-injection upload in `test_fixtures/`.

## 8. How it maps to the brief

| Brief requirement | Where it is met |
|---|---|
| RAG pipeline: ingestion, cleaning, chunking, embedding, retrieval, generation, output controls | Components 2 to 9; each stage is a separate, readable file |
| Citations on 100% of policy answers | Component 9 and the output check |
| Clarification, process guidance, request preparation, handoff | Router routes and the ticket state machine |
| Four app modules | Streamlit pages |
| Memory within the conversation only | Conversation history is kept per session; nothing personal persists |
| Test log with 15+ cases | Section 7, 30 cases |
| Live demo, five scenarios | Five preset buttons in the chat screen, plus a recorded backup |
| "Show the actual settings" | The under-the-hood panel shows route, retrieved passages with scores, and each guardrail decision for the last message |

## 9. Build order

| Phase | What gets built | Done when |
|---|---|---|
| 1 | Ingestion, chunking, embeddings, hybrid retrieval | For 20 known questions the right section is in the top 3 results |
| 2 | Router, answer generation with citations, output checks | In-scope questions are answered with a correct, verifiable citation |
| 3 | Guardrails, handoff, ticket state machine, SQLite | Sensitive, out-of-scope and adversarial cases behave as specified |
| 4 | Test set and runner | `test_log.csv` is generated in one command; failures are fixed and re-run |
| 5 | Streamlit interface with the four modules and the under-the-hood panel | The five demo scenarios run from the screen |
| 6 | Optional: FastAPI layer, Supabase instead of SQLite and Chroma, React front end | Only if time permits |

## 10. Limitations to state in the presentation

- The company, policies and business-case figures are synthetic.
- Login, employee records and tickets are simulated; there is no real HR system behind them.
- Local files and SQLite are right for a prototype, not for production. Production would need real authentication, access control, encryption, monitoring, legal review of the policies and an HR owner for the knowledge base.
- A passing test set shows the prototype behaves as designed on those cases. It is not proof of production readiness.
