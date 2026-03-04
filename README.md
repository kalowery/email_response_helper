# Email Response Helper (Stub)

Runnable stub for inbound email triage that selects relevant documents/URLs, generates recipient guidance, and sends outbound summaries.

Includes a local web UI at `GET /` for pasting recipients + message body and viewing recommended response lines with references.

Document indexing supports `.txt`, `.md`, `.rst`, `.docx`, `.pptx`, and `.pdf`.

## Current retrieval behavior

- Incremental SQLite indexing for file docs + URL catalog
- Lexical retrieval via SQLite FTS5 (`MATCH` + `bm25`)
- Optional embedding similarity with OpenAI embeddings
- Hybrid fusion score (weighted lexical + embedding)

## Run

### Quick start scripts

Use the provided bootstrap scripts to create `.venv`, install dependencies, and start the API.

Linux/macOS (bash):

```bash
./scripts/bootstrap.sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\bootstrap.ps1
```

Optional parameters:

- bash: `HOST=0.0.0.0 PORT=8090 ./scripts/bootstrap.sh`
- PowerShell: `.\scripts\bootstrap.ps1 -Host 0.0.0.0 -Port 8090`

The scripts run Uvicorn with `--reload-dir` scoped to this repo to avoid file-watch issues on large synced folders (OneDrive/iCloud/Dropbox).

Open the local UI:

```text
http://127.0.0.1:8090/
```

### Manual setup

From the parent directory of this repo (`/Users/keithlowery` in this workspace):

```bash
cd /path/to/parent/of/email_response_helper
python3 -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r email_response_helper/requirements.txt
uvicorn email_response_helper.app:app --reload --port 8090
```

If you hit file-watch timeout errors in `--reload`, scope the watcher:

```bash
uvicorn email_response_helper.app:app --reload --reload-dir /path/to/email_response_helper --port 8090
```

Run worker in a second shell:

```bash
python -m email_response_helper.worker
```

If your repo folder is still named `email_recipient_bot`, replace `email_response_helper` with `email_recipient_bot` in module paths above.

## One-command Docker startup

```bash
docker compose up --build
```

`docker-compose.yml` defaults container package name to `email_response_helper`. If your local folder is still `email_recipient_bot`, set:

```bash
export PACKAGE_NAME=email_recipient_bot
docker compose up --build
```

## Environment Variables

- `BOT_EMAIL` (default: `bot@example.com`)
- `BOT_DOCS_ROOT` (default: `knowledge/docs`)
- `BOT_URL_CATALOG` (default: `knowledge/urls.json`)
- `BOT_SQLITE_PATH` (default: `bot_state.sqlite3`)
- `BOT_TOP_K` (default: `5`)
- `LLM_GATEWAY_KEY` (optional; preferred over `OPENAI_API_KEY` when set)
- `OPENAI_API_KEY` (optional fallback)
- `OPENAI_MODEL` (default: `gpt-5-mini`)
- `LLM_BASE_URL` (optional; preferred over `OPENAI_BASE_URL` when set)
- `OPENAI_BASE_URL` (optional fallback for OpenAI-compatible providers)
- `BOT_EMBEDDINGS_ENABLED` (default: `true`)
- `OPENAI_EMBEDDING_MODEL` (default: `text-embedding-3-small`)
- `BOT_HYBRID_LEXICAL_WEIGHT` (default: `0.55`)
- `BOT_HYBRID_EMBEDDING_WEIGHT` (default: `0.45`)
- `TWILIO_ACCOUNT_SID` (optional)
- `TWILIO_AUTH_TOKEN` (optional)
- `TWILIO_FROM_NUMBER` (optional)
- `SMTP_HOST` (optional)
- `SMTP_PORT` (default: `587`)
- `SMTP_USERNAME` (optional)
- `SMTP_PASSWORD` (optional)
- `SMTP_FROM_EMAIL` (optional)
- `BOT_WORKER_POLL_SECONDS` (worker only; default: `1.5`)

If Twilio credentials are missing, outbound messages are printed to console.
If SMTP credentials are missing, digest emails are printed to console.

When `LLM_GATEWAY_KEY` is active, the OpenAI client is initialized in gateway mode:

- `api_key="dummy"`
- `default_headers["Ocp-Apim-Subscription-Key"] = LLM_GATEWAY_KEY`
- `default_headers["user"] = current OS username`

## API

### `GET /health`

Returns service and provider status.

Useful OpenAI diagnostics in the response:

- `openai_api_key_configured`
- `openai_api_key_source` (`LLM_GATEWAY_KEY` or `OPENAI_API_KEY`)
- `openai_base_url`
- `llm_provider` (`OpenAILLM` or `HeuristicLLM`)
- `llm_last_mode` (`openai` or `fallback`)
- `llm_last_error` (most recent fallback reason, if any)
- `llm_step_errors` (per-step OpenAI errors for query/references/recommendations/draft)
- `llm_step_modes` (per-step mode: `openai` or `fallback`)

`OpenAILLM` prefers the Responses API and automatically falls back to Chat Completions if Responses is unavailable for the configured deployment.

### `GET /`

Serves a local web UI for quick manual testing:

- paste recipient list (comma/semicolon/newline)
- paste message body (full thread supported)
- submit to `/process-email` (`dry_run=true`)
- review a fully formed email draft + cited references

### `POST /refresh-index`

Reloads and reindexes file/URL knowledge sources.

### `POST /process-email`

Request:

```json
{
  "dry_run": true,
  "email": {
    "subject": "Need rollout references",
    "body": "Please send docs on API limits and billing retries.",
    "sender": "lead@example.com",
    "to": ["bot@example.com", "ops@example.com"],
    "cc": ["finance@example.com"]
  }
}
```

Response includes:

- `run_id`
- recipient list excluding the bot mailbox
- automatic recipient extraction from thread header blocks (`To:`/`Cc:`) when `to`/`cc` are empty
- cited references (reference + one-sentence relevance)
- per-recipient recommended response lines
- `email_draft` (`subject`, `to`, `cc`, `body`) ready for email composition
- `forwarded_detected` flag

### `POST /ingest/email`

Queues a normalized email payload for worker processing.

### `POST /webhooks/gmail`

Webhook ingress for Gmail events. For this stub, send either:

- `email` (normalized body), or
- `message_id` (fetch-by-id intentionally unimplemented)

### `POST /webhooks/graph`

Webhook ingress for Microsoft Graph events. Same payload contract as Gmail webhook.

## Tests

Hybrid retrieval unit test:

```bash
python -m unittest -v tests.test_hybrid_retrieval
```

Live OpenAI integration test:

```bash
python -m unittest -v tests.test_live_openai_selection
```

If `OPENAI_API_KEY` is not set, the live integration test is skipped.

## Windows Notes

- Use `python` or `py -3` consistently. The script auto-detects either.
- If PowerShell blocks scripts, run:
  - `Set-ExecutionPolicy -Scope Process Bypass`
  - then run `.\scripts\bootstrap.ps1`
- If you need to access from another machine on your network, bind to `0.0.0.0`:
  - `.\scripts\bootstrap.ps1 -Host 0.0.0.0 -Port 8090`
  - allow inbound TCP 8090 in Windows Firewall.
- If native Windows tooling is inconsistent, run in WSL:
  1. Install WSL and Ubuntu (`wsl --install` from elevated PowerShell, then reboot if prompted).
  2. Open Ubuntu terminal and `cd` to your repo.
  3. Run `./scripts/bootstrap.sh`.
  4. Open `http://127.0.0.1:8090/` from Windows browser.

## Forwarded email behavior

When forwarded content is detected in an inbound body (for example `Begin forwarded message` or `Original Message` blocks), the service:

1. Extracts original subject/body and original `To`/`Cc` recipients.
2. Produces references plus one-sentence recommendations per original recipient.
3. On `dry_run=false`, sends a single digest email back to the forwarder with recommendations and citations.

## Notes

- This is a stub, not production hardened.
- Graph/Gmail message fetch adapters remain `NotImplementedError`.
- Production hardening should add OAuth mailbox fetch, stronger queue durability, ACL enforcement, and structured observability.
