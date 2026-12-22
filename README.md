# ODB SHADY 6.9
## Dotson's Super AI

ODB SHADY 6.9 is an independent, modular personal AI assistant project by Dotson Labs.

## Current foundation

- Shady's stable identity and behavioral principles
- Provider-neutral model adapter contract
- Multi-provider routing with preferred-model selection and ordered fallback
- Local SQLite memory and session-scoped conversation history
- Authenticated chat attachments for photos, PDFs, Word, Excel, CSV, Markdown, and text files
- Transient file processing with size/type validation; raw attachment bytes are not stored in chat history
- Vision-aware routing to a configured image-capable provider
- Relevant-memory retrieval for conversations
- Allowlisted tool registry with argument validation
- Risk-classified tool execution
- One-time, action-specific approval requests for non-read-only tools
- Local audit trail that records action metadata without raw arguments
- Model-assisted task-plan proposals with strict registered-tool validation\n- Persistent task plans with ordered steps and SQLite-backed progress
- Resumable step-by-step task coordinator
- Human approval pauses for every non-read-only task action
- Explicit task cancellation and failure tracking
- Automated task-orchestration tests

## Quick start

Requires Python 3.11 or newer.

```bash
python -m venv .venv
```

Activate the virtual environment, then install the project and test dependencies:

```bash
pip install -e ".[dev]"
pytest
```

The SQLite database is created locally at `data/shady.sqlite3` by default. Set `SHADY_DB_PATH` to choose another path; it applies to memories, chat history, approvals, audit records, and task plans alike. Keep database files and credentials out of Git.

## Run the web interface

The repository includes a small standard-library web server and an owner-token-protected chat API. Install the project, then set these environment variables in the server environment:

- `SHADY_API_KEY` and `SHADY_MODEL` for the selected model endpoint
- `SHADY_ACCESS_TOKEN` — a private random access code of at least 32 characters
- Optional `SHADY_API_BASE_URL`, `SHADY_PROVIDER_NAME`, `SHADY_TIMEOUT_SECONDS`, and `PORT`

Generate an access code locally with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Start the server with:

```bash
python serve.py
```

Open the server address in a browser. The landing page's Enter button opens the chat panel. The owner enters the access code once; it is exchanged for a signed, HttpOnly, seven-day session cookie scoped to the same origin, so the code itself is not kept in the page. Over plain HTTP (local development only) the cookie is sent without the `Secure` flag and without the `__Host-` prefix, which browsers refuse on insecure origins. The API validates the token, session UUID, message size, attachments, and configured model before calling Shady. The chat composer supports up to four files (6 MB each, 24 MB total): JPEG/PNG/WebP photos, text-based PDFs, DOCX, XLSX, PPTX, CSV, Markdown, and UTF-8 text. Photos require the optional vision-capable Gemini provider; document text is extracted server-side. Scanned PDFs without a text layer are not OCR'd. Raw file bytes are sent to the selected model provider for the request but are not written to SQLite or application logs; only filenames are retained in conversation history. The health endpoint does not reveal credentials.

Do not deploy the service publicly until all three required secrets are configured in the host's private environment settings and HTTPS is enabled. The access code is a single-owner shared secret, not a multi-user account system. Rotate it immediately if exposed. Model usage can incur charges.

## Tool execution model

Application code must explicitly register each available tool in `ToolRegistry`. The model does not get arbitrary shell, filesystem, network, or database access merely by asking for it.

- Read-only tools can execute after argument validation.
- Reversible, consequential, and destructive tools require a matching approval request.
- Approval requests are action-specific and can be consumed only once.
- Unknown tools and undeclared arguments are rejected.
- The audit log records action name, risk, status, and safe metadata—not raw tool arguments.

The application must present the approval request to the user and call `ApprovalStore.approve` only after receiving the user's explicit confirmation. A future user interface must authenticate that approval step; the current library is the enforcement foundation, not a complete approval UI.

## Task planning and execution

Trusted application code can create a task from an ordered list of registered tool steps using `TaskCoordinator`. The plan is validated against the allowlisted `ToolRegistry` before it is saved. Task and step state is persisted in SQLite, so queued, running, waiting-approval, completed, failed, and cancelled work can be inspected after a restart.

Call `run_next(task_id)` to advance one step. Read-only steps execute after validation. Any other risk class pauses and creates an action-specific approval request. An authenticated application interface must obtain explicit confirmation before calling `approve_and_run(..., user_confirmed=True)`. The coordinator never approves on the model's behalf, and a step executes only after the one-time approval is consumed by `ToolExecutor`. A denied approval marks the step failed; cancellation also requires explicit confirmation.

Plans store their JSON arguments in the local SQLite database. Do not include passwords, API keys, payment data, or other secrets. Protect the database file. This is a deterministic task runner, not yet an LLM task planner or background worker: a future planner may propose plans, but the application must validate them and keep the approval boundary.

## Model-assisted planning

`TaskPlanner` can ask any configured `ModelRouter` provider to propose a task plan. It supplies the model with the registered tool catalog, then strictly parses the returned JSON and rejects unknown tools, undeclared arguments, malformed steps, and plans outside the configured step limit. The planner only proposes; it does not execute tools or grant approvals. A validated `TaskPlan` can be passed to `TaskCoordinator.create(title, steps)` for persistence and controlled execution.

A model provider must be configured before model-assisted planning can run. No provider or API credentials are bundled in this repository. Until a runtime key and model are configured, plans can still be created directly in trusted application code.

## Connecting models

The repository includes an OpenAI-compatible chat-completions adapter in `src/shady/openai_compatible.py`. It uses Python's standard library and can connect to an OpenAI API endpoint or another endpoint implementing the same chat-completions request/response shape.

Set these private environment variables in the deployment/runtime environment:

- `SHADY_API_KEY` — required secret API key
- `SHADY_MODEL` — required model identifier supported by your endpoint
- `SHADY_API_BASE_URL` — optional; defaults to `https://api.openai.com/v1`
- `SHADY_PROVIDER_NAME` — optional display name; defaults to `primary`
- `GEMINI_API_KEY` — optional vision-capable provider key; Gemini is used for photo understanding when configured
- `GEMINI_MODEL` — optional Gemini model; defaults to `gemini-2.5-flash`
- `SHADY_TIMEOUT_SECONDS` — optional model request timeout; defaults to 45
- `SHADY_SEARCH_API_KEY` — optional personal Tavily API key; without it Shady uses Tavily's free, rate-limited keyless mode
- `SHADY_SEARCH_ENABLED` — optional `false` to disable web research; defaults to `true`
- `SHADY_SEARCH_TIMEOUT_SECONDS` — optional search timeout; defaults to 12 seconds
- `SHADY_SEARCH_MAX_RESULTS` — optional source limit from 1 to 8; defaults to 5

Copy `.env.example` as a reference only. The application does not automatically load a local `.env` file. Configure secrets in your shell or hosting platform's private environment settings. Never commit a real API key.

Example application setup:

```python
from shady import ConversationService, MemoryStore, build_router_from_env

router = build_router_from_env()
memory = MemoryStore()
conversation = ConversationService(router=router, memory=memory)
```

The adapter sends requests only when the application calls it. Model usage may incur provider charges; costs, limits, and billing are controlled by the selected provider. No API key is included in this repository.

## Web research

Shady retrieves web sources for factual and time-sensitive questions through Tavily's free, rate-limited keyless mode by default. You can optionally add `SHADY_SEARCH_API_KEY` for your own account limits, or set `SHADY_SEARCH_ENABLED=false` to disable search. Search failures do not block chat. Retrieved excerpts are bounded, treated as untrusted reference material, and supplied to the selected model with exact source URLs; the model is instructed to cite only those URLs and disclose conflicting or insufficient evidence. Search does not grant the model arbitrary network access.

If keyless limits become restrictive, create a Tavily API key and add it as the private Render environment variable `SHADY_SEARCH_API_KEY`. Never put the key in Git, the browser, or chat memory. Keyless requests are rate-limited; keyed usage is subject to your Tavily account limits and plan.

## Writing code

The web interface has a **Write code** mode. The model proposes a plan built only from the registered code tools, and nothing runs until the owner approves each step.
* `list_files` and `read_file` are read-only and run immediately.
* `write_file` creates or replaces a file and always requires approval.
* `run_python` runs a `.py` file already in the workspace and always requires approval.
Files live in `SHADY_WORKSPACE` (default `data/workspace`), and no path can escape that directory. Scripts run in a child process with CPU, memory and file-size limits and a 15 second timeout. This is a guard rail, not a hardened sandbox: approved code runs on the same machine as the server, so keep the owner token private and keep the workspace out of Git. Code execution is local and free; only the model call that proposed the plan uses a provider.

## Safety and control

- Memory is local-first and can be listed, saved, or deleted from the chat panel (`GET /api/memories`, `POST /api/memories`, `POST /api/memories/delete`) or through `MemoryStore`. Saved memories are matched against each new message and offered to the model as reference.
- Code tasks are planned with `POST /api/tasks`, advanced one step at a time with `POST /api/tasks/step`, and only executed after `POST /api/tasks/approve`. `POST /api/tasks/deny` marks the step failed without running it.
- Do not save passwords, API keys, payment details, or other secrets as memories.
- Consequential and destructive actions require explicit user approval.
- Model fallback is limited to configured providers; it does not silently add services or spend money.
- Audit records are local and should be protected like other application data.

## Roadmap

1. Run and harden the current test suite.
2. Configure the included model adapter with a provider key and supported model.
3. Add authenticated approval UI and secure tool sandboxing.
4. Add a model-assisted planner, authenticated approval UI, and background worker.
5. Add web research, project integrations, voice, and secure deployment.
6. Add backup, restore, monitoring, and emergency-stop controls.

## Project boundary

This is a clean rebuild. The original `Dotsons-AI-LAB` repository remains untouched.

## Developer

Dotson Labs
