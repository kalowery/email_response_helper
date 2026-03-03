# Multi-Recipient Email Reference Bot (Stub)

Runnable stub for inbound email triage that selects relevant documents/URLs, generates recipient guidance, and sends outbound summaries.

## Current retrieval behavior

- Incremental SQLite indexing for file docs + URL catalog
- Lexical retrieval via SQLite FTS5 (`MATCH` + `bm25`)
- Optional embedding similarity with OpenAI embeddings
- Hybrid fusion score (weighted lexical + embedding)

## Run

```bash
python3 -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app:app --reload --port 8090
```

Run worker in a second shell:

```bash
python worker.py
```

## One-command Docker startup

```bash
docker compose up --build
```

## Environment Variables

- `BOT_EMAIL` (default: `bot@example.com`)
- `BOT_DOCS_ROOT` (default: `knowledge/docs`)
- `BOT_URL_CATALOG` (default: `knowledge/urls.json`)
- `BOT_SQLITE_PATH` (default: `bot_state.sqlite3`)
- `BOT_TOP_K` (default: `5`)
- `OPENAI_API_KEY` (optional)
- `OPENAI_MODEL` (default: `gpt-5-mini`)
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

## API

### `GET /health`

Returns service and provider status.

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
- cited references (reference + one-sentence relevance)
- per-recipient recommended response lines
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

## Forwarded email behavior

When forwarded content is detected in an inbound body (for example `Begin forwarded message` or `Original Message` blocks), the service:

1. Extracts original subject/body and original `To`/`Cc` recipients.
2. Produces references plus one-sentence recommendations per original recipient.
3. On `dry_run=false`, sends a single digest email back to the forwarder with recommendations and citations.

## Notes

- This is a stub, not production hardened.
- Graph/Gmail message fetch adapters remain `NotImplementedError`.
- Production hardening should add OAuth mailbox fetch, stronger queue durability, ACL enforcement, and structured observability.
