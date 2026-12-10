# FinAssist

FinAssist checks invoices against purchase orders and company policy, then explains the result in plain English. It recommends an action. A person makes the final decision.

- **Synthetic data only.** No payments, no real finance system, no login yet (demo use only).
- **Stack:** Streamlit UI, FastAPI backend, Gemini (extraction and explanations), LangChain RAG, Oracle AI Database Free (tables and vector search), Docker Compose.
- **Design rule:** Python does the exact checks. Gemini does the language work and must cite policy sections.

## Folder layout

```
app/        config, rules (checks), chunking, extract, rag, service, main (FastAPI), db, seed, ingest
app/prompts/   prompt templates (answer v1 and v2, extract, explain, email)
ui/         streamlit_app.py (Upload, Chat, Dashboard)
data/       policy.md, generate_data.py (creates seed data and PDFs)
db/         create_user.sql (one-time Oracle user)
tests/      test_rules.py, test_answer_key.py, eval_questions.csv, run_eval.py
```

## Before you start (personal laptop)

1. Install Docker Desktop and Git.
2. Get a Gemini API key.
3. Copy `.env.example` to `.env` and replace every `REPLACE_...` value. Keep `.env` private; it is in `.gitignore`.

## First-time setup

Run these in PowerShell, from the project folder.

```powershell
docker compose up -d oracle
```

Oracle takes several minutes on first start. Wait until `docker compose logs oracle` shows that the database is ready. Then create the app user. Replace the password in `db/create_user.sql` first, so it matches `DB_PASSWORD` in `.env`.

```powershell
Get-Content db\create_user.sql | docker compose exec -T oracle sqlplus -s "sys/<ORACLE_PWD>@//localhost:1521/FREEPDB1 as sysdba"
```

Build and generate the synthetic data:

```powershell
docker compose build
docker compose run --rm api python -m data.generate_data
```

Start the services, then load the data and the policy index:

```powershell
docker compose up -d api ui
docker compose run --rm api python -m app.seed
docker compose run --rm api python -m app.ingest
```

Open the app at http://localhost:8501 and the API docs at http://localhost:8000/docs.

## Checks and evaluation

```powershell
docker compose run --rm api pytest -q
docker compose run --rm api python -m tests.run_eval
docker compose run --rm api python -m tests.run_eval --prompt v2
```

`run_eval` reports:
- rule checks against the planted-error answer key (planted errors caught, clean invoices wrongly flagged)
- extraction accuracy on the generated PDFs
- policy answers: retrieval hits and keyword accuracy on 25 questions

Results go to `tests/results/`, and each run adds a line to `tests/results/scores.csv`. Use this to record each prompt version's score, as the guide asks.

## Try it

1. Upload `data/invoices/INV-104.pdf`. It should be **Flagged for review** with an over-PO flag for INR 9,000 (18%).
2. Upload a PDF with missing fields. The app asks for the values, then checks again.
3. On Chat, ask "What is the limit over a purchase order?" and check the sources.
4. On Dashboard, draft a vendor email and approve or reject with a comment.

## Changing things

- **Policy:** edit `data/policy.md`, then run `docker compose run --rm api python -m app.ingest`.
- **Thresholds:** the 5% PO tolerance and INR 1 math tolerance are in `app/rules.py`. Change them there and in `data/policy.md` together.
- **Models:** set `GEMINI_CHAT_MODEL` and `GEMINI_EMBEDDING_MODEL` in `.env`.
- **Prompts:** `PROMPT_VERSION` in `.env` selects the answer prompt. Extract, explain and email prompts are fixed at v1.

## Known limits

- It cannot detect a well-made fake with matching records.
- Scanned or unusual layouts fail without OCR (a later step).
- The model can be wrong, so a person approves every invoice.
- Without login, this is a demo and not fit for real use.

## Verify on first run

This code was written without being run. On the first run, check these, because library details can change between versions:
- `langchain_oracledb` `OracleVS` constructor and `add_texts` / `similarity_search` signatures
- `langchain_google_genai` model names and the embedding model
- Oracle container image name and the `sqlplus` connect string in the setup steps

## Evaluation results

All data is synthetic (9 vendors, 9 purchase orders, 13 invoices, 8 planted errors). Results come from `python -m tests.run_eval` and `pytest`, with Gemini `gemini-3.5-flash-lite` and Oracle AI Database Free.

| Check | Result |
| --- | --- |
| Unit tests | 16 passed |
| Planted errors caught by the rules | 8 of 8 |
| Clean invoices wrongly flagged | 0 of 5 |
| Invoice field extraction (number, total, bank account, PO number) | 13/13 invoices, all four fields |
| Policy questions answered correctly, prompt v1 | 25/25 |
| Policy questions answered correctly, prompt v2 | 25/25 |
| Right policy section retrieved (questions with a policy answer) | 18/18 |

The two prompt versions tied on this question set. The test set is small and written by the project author, so these numbers show the pipeline works end to end, not accuracy on real finance documents.

## Limitations

- Flags mean "review this", not "this is fraud". A well-made fake that matches real records would not be caught.
- Text-based PDFs only; scanned invoices need OCR, which is not included.
- There is no login, so this is a demo and not fit for real use.
