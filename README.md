# CodeGuard AI

CodeGuard AI is a local-first, full-stack repository security and verification tool. It accepts a ZIP archive or a public GitHub HTTPS URL, performs rule-based and optional LLM-assisted analysis, generates Python pytest checks, creates a separate proposed-fix copy, and produces downloadable reports.

> **Important:** CodeGuard AI is a demonstration and developer-assistance tool, not a security certification or an authoritative code audit. Its findings are heuristic and must be reviewed by a developer.

## Table of contents

- [Overview](#overview)
- [Architecture](#architecture)
  - [Stage 1: User interface and authentication](#stage-1-user-interface-and-authentication)
  - [Stage 2: Repository input and validation](#stage-2-repository-input-and-validation)
  - [Stage 3: Repository processing and code parsing](#stage-3-repository-processing-and-code-parsing)
  - [Stage 4: AI and static-analysis pipeline](#stage-4-ai-and-static-analysis-pipeline)
  - [Stage 5: Verification engine](#stage-5-verification-engine)
  - [Stage 6: Report generation and history](#stage-6-report-generation-and-history)
- [Implemented features](#implemented-features)
- [Technology stack](#technology-stack)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Running the application](#running-the-application)
- [Using the application](#using-the-application)
- [API reference](#api-reference)
- [Analysis behavior](#analysis-behavior)
- [Authentication and authorization](#authentication-and-authorization)
- [Docker verification](#docker-verification)
- [Storage and privacy](#storage-and-privacy)
- [Testing](#testing)
- [Project structure](#project-structure)
- [Security considerations](#security-considerations)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Version and status](#version-and-status)

## Overview

CodeGuard AI provides a complete synchronous repository-analysis workflow:

1. A user registers or signs in.
2. The user submits a ZIP repository or a public GitHub repository URL.
3. The backend validates the request and securely extracts or shallow-clones the repository.
4. Supported source files are identified and parsed.
5. Python bug and security rules and basic Java security rules generate findings.
6. Optional GPT-4o-mini review refines findings and fix suggestions.
7. Python AST analysis generates behavior tests or declaration smoke tests.
8. A separate modified repository copy receives deterministic proposed fixes.
9. Docker runs the original and modified repositories against generated and repository tests.
10. JSON, Markdown, HTML, patch, test, and analysis-history views are made available.

The original repository is not modified automatically.

## Architecture

CodeGuard AI is a staged, local-first pipeline. A request begins in the React dashboard, passes through an authenticated FastAPI API, moves through repository intake and static analysis, and finishes with report generation and downloadable artifacts. The original repository remains read-only; proposed fixes are tested from a separate copy.

```mermaid
flowchart LR
    U[Developer / browser] --> F[React 18 frontend]
    F -->|HTTPS / REST| A[FastAPI API gateway]

    subgraph Authentication["1. Authentication stage"]
        A --> AS[Auth service]
        AS --> AC[PBKDF2-SHA256 passwords]
        AS --> JT[HS256 access JWT]
        AS --> RS[Rotating refresh sessions]
        AS --> AD[Account lockout and reset]
        AC --> DB1[(auth.sqlite3)]
        JT --> F
        RS --> DB1
        AD --> DB1
    end

    subgraph Intake["2. Repository input stage"]
        A --> RP[Repository processor]
        RP --> Z[ZIP validation and extraction]
        RP --> G[GitHub metadata and shallow clone]
        Z --> IN[Safe repository copy]
        G --> IN
    end

    subgraph Processing["3. Repository processing stage"]
        IN --> IP[Source discovery]
        IP --> LI[Language identification]
        LI --> CP[Code parser]
        CP --> SYM[Symbol index]
        CP --> PS[Python AST sources]
        CP --> JS[Lexical source index]
    end

    subgraph Analysis["4. AI and static-analysis stage"]
        PS --> BD[Bug detection agent]
        PS --> SA[Security analysis agent]
        IN --> TG[Test generation agent]
        BD --> FD[(Finding set)]
        SA --> FD
        FD --> CF[Code-fixing agent]
        FD --> LLM[Optional LLM review]
        LLM -->|Refines existing findings| FD
        CF --> MOD[Modified repository copy]
        TG --> TEST[Generated pytest file]
    end

    subgraph Verification["5. Verification stage"]
        IN --> VE[Verification engine]
        MOD --> VE
        TEST --> VE
        VE --> DO[Docker sandbox]
        DO --> PY[Pytest]
        PY --> CMP[Original vs modified comparison]
    </subgraph

    subgraph Outputs["6. Reporting and history stage"]
        FD --> RG[Report generator]
        CF --> RG
        TG --> RG
        CMP --> RG
        RG --> JSON[JSON report]
        RG --> MD[Markdown report]
        RG --> HTML[HTML report]
        RG --> PATCH[Proposed-patch JSON]
        RG --> DB2[(history.sqlite3)]
        JSON --> F
        MD --> F
        HTML --> F
        PATCH --> F
        TEST --> F
        DB2 --> F
    end

    F --> U
```

### Stage 1: User interface and authentication

**Substage 1.1 - Browser dashboard**

- The React 18 application provides account registration/login, ZIP upload, public GitHub submission, GitHub metadata preview, analysis history, finding review, verification logs, and report downloads.
- The frontend stores short-lived access tokens and refresh tokens in browser local storage.
- `src/services/api.js` adds bearer credentials to protected requests and automatically rotates the refresh token when an access token returns `401`.

**Substage 1.2 - API boundary**

- FastAPI receives REST, JSON, and multipart requests and applies request-context middleware, rate limiting, CORS policy, Pydantic request validation, and authentication dependency checks.
- Health and readiness endpoints provide liveness and data-directory readiness; protected analysis and report endpoints are owned by the authenticated user.
- The result is returned synchronously to the browser because repository analysis, report generation, and optional verification run as one backend request.

**Substage 1.3 - Identity and sessions**

- Passwords are salted and hashed with PBKDF2-SHA256 using 200,000 iterations.
- HS256 JWT access tokens identify the current user and expire after the configured access-token lifetime.
- Refresh tokens are random opaque values whose hashes are stored in SQLite. Refresh performs one-time session rotation.
- Account lockout, password reset, password change, disabled-account checks, and token-version revocation are handled by `auth_service.py`.
- `auth.sqlite3` stores users, refresh sessions, and password-reset tokens.

**Interconnection:** The frontend obtains tokens from the authentication API, sends the access token to the API gateway, and uses the refresh endpoint to renew expired sessions. The authenticated `user_id` is propagated to history storage so reports can only be read by their owner.

### Stage 2: Repository input and validation

**Substage 2.1 - ZIP upload**

- The frontend sends the `.zip` file as multipart form data.
- The API enforces the filename suffix and maximum upload size, then writes the archive to the analysis-specific temporary workspace.
- `extract_zip()` rejects unsafe paths, traversal, absolute and Windows-drive paths, symbolic links, null bytes, file-count limits, and the 200 MiB expanded-size limit.
- Supported source files larger than 1 MiB are rejected; regular extracted files are copied to the repository workspace.

**Substage 2.2 - Public GitHub repository**

- The API validates an HTTPS `github.com/owner/repository` URL and rejects credentials, queries, fragments, private-host targets, and nonstandard ports.
- GitHub REST metadata is retrieved for preview information such as owner, name, visibility, primary language, description, and default branch.
- `git clone --depth 1` creates a shallow copy of the public repository. Private repositories and branch-specific URLs are not supported.

**Substage 2.3 - Analysis workspace**

- Each submission receives a UUID and workspace under `data/analyses/<analysis-id>`.
- The ZIP archive is removed after extraction. GitHub and ZIP repositories are then passed through the same inspection pipeline.
- No original repository is modified by analysis or fixing.

**Interconnection:** Both input paths converge into a common `source` directory and call `_analyze()`, which ensures that ZIP and GitHub repositories receive identical parsing, agent, verification, and reporting behavior.

### Stage 3: Repository processing and code parsing

**Substage 3.1 - File discovery**

- `inspect_repository()` walks the repository while excluding `.git`, dependency directories, virtual environments, build output, caches, and hidden directories.
- It identifies supported extensions, skips symlinks and oversized files, counts source files and languages, and enforces the configured source-file limit.
- Python and Java source are separated for specialized rules; all supported source is retained for symbol discovery.

**Substage 3.2 - Structural and lexical parsing**

- Python uses the standard-library `ast` module to identify functions, async functions, classes, and imports.
- Java, JavaScript/JSX, TypeScript/TSX, Go, Rust, C/C++, C#, Ruby, PHP, Swift, and Kotlin use language-specific regular-expression parsers.
- The parser extracts imports, classes/types, interfaces/enums/records/actors where applicable, and function/method declarations.
- Parsed symbols are stored in the report and capped at 1,000 entries.

**Substage 3.3 - Source context**

- For each file, the processor retains a UTF-8 text source map and a relative repository path.
- These values are used to attach findings to exact files and lines, construct LLM review context, generate tests, and locate proposed fixes.

**Interconnection:** Repository inspection creates the shared inputs for all subsequent agents: `python_sources`, `java_sources`, `source_files`, `files`, `languages`, and `symbols`.

### Stage 4: AI and static-analysis pipeline

**Substage 4.1 - Bug detection**

- The Python bug agent parses source with `ast` and identifies literal or possible division by zero and empty or `pass`-only exception handlers.
- Each result becomes a Pydantic `Finding` containing a stable ID, category, severity, line, source line, explanation, suggestion, and confidence.

**Substage 4.2 - Security analysis**

- The Python security agent statically detects `eval()`, hardcoded credential-like assignments, common secret/token patterns, dynamically constructed SQL, and `shell=True` subprocess calls.
- The Java agent applies regex checks for dynamic evaluation and credential-like string assignments.
- These agents cover Python and Java specifically; other detected languages are indexed and reported but do not receive equivalent rule-based findings.

**Substage 4.3 - Optional LLM review**

- If `OPENAI_API_KEY` is configured, the LLM review stage sends at most the first 20 findings and nearby source context to an OpenAI-compatible chat-completions endpoint.
- The default model is `gpt-4o-mini`; `CODEGUARD_LLM_MODEL` and `CODEGUARD_LLM_BASE_URL` can override the model or endpoint.
- The model receives strict instructions to return JSON only, review existing findings, and not invent findings.
- A review can refine the message, fix suggestion, or confidence, but findings marked as likely invalid are left in the original static result set.

**Substage 4.4 - Test generation**

- The test-generation agent scans Python functions and async functions.
- It generates declaration smoke tests for unknown behavior and inferred behavior tests for constant returns, parameter names, annotations, defaults, and simple arithmetic expressions.
- It creates a separate `test_codeguard_generated.py` under the analysis report directory.
- The repository source and existing test suite are not rewritten by this stage.

**Substage 4.5 - Code fixing**

- The code-fixing agent copies the original repository to `modified-repository`.
- It applies deterministic fixes for supported division, `eval()`, subprocess shell mode, Python credentials, empty exception handlers, Java credentials, and Java dynamic evaluation cases.
- Unsafe or context-dependent findings remain `manual`; dynamic SQL is not rewritten; unsupported files and ambiguous changes become `skipped` or `manual`.
- Proposed patch records are written to `proposed-patches.json` with original text, suggested text/status, and review-required metadata.

**Interconnection:** Static findings and optional LLM review share the same `Finding` objects. Test generation reads repository Python sources independently, while code fixing reads the same findings and writes only to the modified copy. The original, modified copy, findings, and generated tests feed the verification and report stages.

### Stage 5: Verification engine

**Substage 5.1 - Docker readiness**

- The verification engine checks for Docker, the Docker daemon, and the configured local runner image.
- The default runner is `codeguard-python-runner:3.12`, built from `backend/verification/Dockerfile` with a Python 3.12 slim image and pytest.
- If Docker or the image is unavailable, the report is completed with verification status `unavailable` rather than aborting static analysis.

**Substage 5.2 - Restricted test execution**

- Original and modified repositories are mounted read-only at `/workspace`.
- Generated tests are mounted read-only at `/generated-tests`.
- Containers use no network, a read-only root filesystem, dropped Linux capabilities, no-new-privileges, a 64-process limit, 256 MiB memory, one CPU, and a 64 MiB `/tmp` mount.
- pytest runs with plugin autoload disabled and a timeout controlled by `CODEGUARD_ANALYSIS_TIMEOUT`.
- Output is captured and bounded to prevent oversized Docker logs.

**Substage 5.3 - Result parsing and comparison**

- The engine records exit code, duration, timeout, stdout, stderr, pass/fail/error/skip counts, xfail/xpass/deselection counts, and status.
- It runs pytest against both repositories when a modified copy exists.
- A comparison reports passed, failed, and error deltas plus whether the exit code changed.

**Interconnection:** The verification stage does not decide or apply fixes. It verifies the modified copy created by the code-fixing agent and returns a machine-readable comparison to the report generator.

### Stage 6: Report generation and history

**Substage 6.1 - Report assembly**

- `_analyze()` combines repository metadata, language counts, symbols, findings, LLM review metadata, test ideas, code-fix records, and verification results into one report object.
- `report_generator.py` serializes the report as JSON and renders Markdown and HTML versions.

**Substage 6.2 - Downloadable artifacts**

- The API exposes the JSON, Markdown, HTML, generated pytest, and proposed-patch artifacts.
- Download endpoints re-check analysis ownership and return the files through authenticated FastAPI routes.

**Substage 6.3 - Persistent history**

- The complete report is stored in `history.sqlite3`, associated with the authenticated `owner_id`.
- The history endpoint returns a bounded list of summaries, while the result endpoint returns the complete report.
- Analysis files, SQLite databases, and generated artifacts share `CODEGUARD_DATA_DIR`, by default `../data` relative to the backend working directory.

**Interconnection:** Report generation is the final convergence point. It receives static findings and source metadata from repository processing, test ideas from test generation, proposed changes from the fixing agent, and execution details from Docker verification. The frontend reads this report and exposes it through dashboard views and authenticated downloads.

## Implemented features

### Repository input

- Maximum-size ZIP uploads.
- Public `https://github.com/owner/repository` URL validation.
- Public GitHub metadata retrieval.
- Shallow cloning of the repository default branch.
- Unsafe ZIP path, traversal, absolute-path, symbolic-link, file-count, and expanded-size checks.
- Exclusion of hidden directories and common generated/dependency directories.
- Source-file size limits.

### Code parsing

The project identifies these languages:

| Language | Symbol and structure parsing |
| --- | --- |
| Python | Python AST: functions, async functions, classes, imports |
| Java | Classes, interfaces, enums, records, imports, methods |
| JavaScript / JSX | Classes, functions, arrow functions, imports |
| TypeScript / TSX | Classes, functions, arrow functions, imports |
| Go | Types, interfaces, structs, functions, imports |
| Rust | Modules, uses, structs, enums, traits, implementations, functions |
| C / C++ | Headers, classes, structs, enums, functions |
| C# | Classes, interfaces, structs, enums, records, imports, methods |
| Ruby | Classes, modules, methods, imports |
| PHP | Classes, interfaces, traits, enums, functions, imports |
| Swift | Classes, structs, enums, protocols, actors, functions, imports |
| Kotlin | Classes, interfaces, objects, enum classes, functions, imports |

Parsing is structural and lexical. It is not a full compiler or semantic-analysis implementation.

### Bug detection

Python checks currently include:

- Literal or possible division by zero.
- Empty exception handlers.
- Exception handlers containing only `pass`.

### Security analysis

Python checks currently include:

- Unsafe `eval()` calls.
- Hardcoded credential-like assignments.
- Common credential/token patterns.
- Dynamically constructed SQL queries.
- `subprocess.run`, `Popen`, or `call` using `shell=True`.

Java checks currently include:

- Dynamic evaluation patterns.
- Credential-like string assignments.

LLM review is optional and is used to refine existing findings. It does not create findings from arbitrary code and does not replace static review.

### Code fixing

The code-fixing agent creates a `modified-repository` copy and leaves the original copy untouched.

It can apply deterministic fixes for:

- Literal or guarded division-by-zero cases.
- Python `eval()` conversion to `ast.literal_eval()`.
- `shell=True` conversion to `shell=False`.
- Hardcoded Python credential assignments using `os.getenv()`.
- Empty Python exception handlers using `raise`.
- Java credential assignments using `System.getenv()`.
- Java dynamic-evaluation replacement comments.

Unsafe or context-dependent fixes are marked as manual review. Dynamic SQL construction is not automatically rewritten.

The proposed changes are recorded in `proposed-patches.json` and can be downloaded from the report interface.

### Test generation

For Python functions, the test-generation agent:

- Generates declaration smoke tests when behavior cannot be inferred safely.
- Generates behavioral assertions for constant returns.
- Generates arithmetic assertions for simple `+`, `-`, `*`, `/`, `//`, `%`, and `**` expressions.
- Infers arguments from annotations, parameter names, and defaults.
- Supports generated async-function tests.
- Writes a separate `test_codeguard_generated.py` file.
- Never silently modifies repository tests or source files.

Generated tests are meaningful smoke checks, not evidence of complete functional correctness.

### Verification

When Docker is available and the local runner image exists, verification:

- Runs repository pytest tests.
- Runs generated tests.
- Runs tests inside a restricted container.
- Records pass, fail, error, skip, xfail, xpass, and deselected counts.
- Records exit code, duration, timeout, stdout, and stderr.
- Can compare original and modified repository runs.

### Reports and dashboard

The dashboard includes:

- Overview page.
- ZIP upload page.
- Public GitHub repository page.
- Analysis history.
- Searchable and sortable findings.
- Category and severity filters.
- Suggested fixes and source context.
- Verification logs.
- Original/modified result comparison.
- HTML, JSON, and Markdown exports.
- Generated pytest download.
- Proposed-patch JSON download.

## Technology stack

| Area | Technology |
| --- | --- |
| Frontend | React 18, JavaScript, Vite |
| Backend | Python, FastAPI, Pydantic |
| Python parsing | Standard-library `ast` |
| Structural parsing | Language-specific regular-expression parsers |
| Authentication | PBKDF2-SHA256, HS256 JWT, SQLite refresh sessions |
| Optional LLM | OpenAI-compatible chat-completions API |
| Default LLM | `gpt-4o-mini` |
| Repository verification | Docker and pytest |
| Runner image | `python:3.12-slim-bookworm` |
| Pytest version | 8.4.2 |
| Persistence | Local filesystem and SQLite |
| GitHub input | Git shallow clone |

## Requirements

### Local development

- Windows with PowerShell, or another supported local environment.
- Python 3.10 or newer.
- Node.js 20.19+ or 22.12+.
- npm.
- Git.
- Docker Desktop or Docker Engine, optional for static analysis and required for test execution.

### Production deployment

At minimum:

- HTTPS/TLS at a reverse proxy or platform edge.
- A strong `CODEGUARD_JWT_SECRET` containing at least 32 characters.
- Explicit `CODEGUARD_CORS_ORIGINS`.
- Persistent storage for SQLite and analysis files.
- Backups for authentication and report databases.
- A private, controlled Docker runtime.
- Production email delivery for password-reset tokens.
- A secret manager for API keys and signing secrets.

## Installation

Run all commands from the project root.

### 1. Clone or open the project

```powershell
cd C:\Users\venka\OneDrive\Desktop\codeGuardAI
```

### 2. Create the backend environment

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

If PowerShell virtual-environment activation is blocked:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### 3. Install frontend dependencies

In another terminal:

```powershell
cd C:\Users\venka\OneDrive\Desktop\codeGuardAI\frontend
npm install
```

### 4. Build the Docker pytest runner

In another terminal:

```powershell
cd C:\Users\venka\OneDrive\Desktop\codeGuardAI
docker build --pull `
  -t codeguard-python-runner:3.12 `
  -f backend\verification\Dockerfile `
  backend\verification
```

Docker verification is optional. Static analysis remains available without Docker.

## Configuration

Copy `backend/.env.example` to `backend/.env` and configure the values below.

| Variable | Default | Purpose |
| --- | --- | --- |
| `CODEGUARD_DATA_DIR` | `../data` | SQLite and analysis output directory. Relative to the backend working directory. |
| `CODEGUARD_MAX_UPLOAD_MB` | `50` | Maximum ZIP upload size. |
| `CODEGUARD_MAX_FILES` | `5000` | Maximum source files processed. |
| `CODEGUARD_DOCKER_IMAGE` | `codeguard-python-runner:3.12` | Locally available Docker image for pytest. |
| `CODEGUARD_ANALYSIS_TIMEOUT` | `20` | Seconds allowed for each Docker test run. |
| `OPENAI_API_KEY` | Empty | Enables optional LLM-assisted finding refinement. |
| `CODEGUARD_LLM_MODEL` | `gpt-4o-mini` | OpenAI-compatible model name. |
| `CODEGUARD_LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible API base URL. |
| `CODEGUARD_LLM_TIMEOUT` | `30` | LLM request timeout in seconds. |
| `CODEGUARD_JWT_SECRET` | Development fallback | JWT signing secret. Use at least 32 random characters in production. |
| `CODEGUARD_ACCESS_TOKEN_MINUTES` | `15` | Access-token lifetime. |
| `CODEGUARD_REFRESH_TOKEN_DAYS` | `30` | Refresh-session lifetime. |
| `CODEGUARD_ENV` | `development` | Set to `production` to require the JWT secret and enable HSTS. |
| `CODEGUARD_CORS_ORIGINS` | Local Vite origins | Comma-separated allowed browser origins. |
| `CODEGUARD_RATE_LIMIT` | `120` | General API requests per IP per minute. |
| `CODEGUARD_AUTH_RATE_LIMIT` | `20` | Authentication requests per IP per minute. |
| `CODEGUARD_ENABLE_DEMO_LOGIN` | `false` | Enables the legacy demo login endpoint. |

Generate a local signing secret:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Do not commit `backend/.env`. It is ignored by Git.

## Running the application

### Backend

```powershell
cd C:\Users\venka\OneDrive\Desktop\codeGuardAI\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

If the virtual environment is already active:

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### Frontend

```powershell
cd C:\Users\venka\OneDrive\Desktop\codeGuardAI\frontend
npm run dev
```

### Service URLs

| Service | URL |
| --- | --- |
| Dashboard | `http://127.0.0.1:5173` |
| API | `http://127.0.0.1:8000` |
| Swagger documentation | `http://127.0.0.1:8000/docs` |
| Health endpoint | `http://127.0.0.1:8000/api/health` |
| Readiness endpoint | `http://127.0.0.1:8000/api/ready` |

The Vite development server may fall back to port `5174`; that origin is allowed by the development CORS configuration.

## Using the application

### 1. Create an account

Open the dashboard and register with a username and password.

Password requirements:

- 8 to 128 characters.
- At least one uppercase letter.
- At least one lowercase letter.
- At least one digit.

### 2. Submit a repository

Choose one of these input methods:

- Upload a `.zip` archive.
- Enter a public HTTPS GitHub repository URL.

Private repositories and branch-specific URLs are not supported.

### 3. Review results

Review the findings by category and severity. Open source context and suggested fixes before applying changes.

### 4. Download artifacts

Available artifacts include:

- HTML report.
- JSON report.
- Markdown report.
- Generated pytest file.
- Proposed-patch JSON.

### 5. Examine verification

The Verification Logs page shows Docker status and pytest counts. If Docker is unavailable, the report remains valid but verification is marked unavailable.

## API reference

All API paths use `/api`.

### Health and configuration

| Method | Endpoint | Authentication | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/health` | No | API liveness check |
| `GET` | `/api/ready` | No | Data-directory readiness check |
| `GET` | `/api/config` | No | Current ZIP upload size |

### Authentication

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/auth/register` | Register and issue access/refresh tokens |
| `POST` | `/api/auth/login` | Authenticate and issue tokens |
| `POST` | `/api/auth/refresh` | Rotate a refresh session |
| `POST` | `/api/auth/logout` | Revoke a refresh session |
| `GET` | `/api/auth/me` | Return the authenticated account |
| `POST` | `/api/auth/change-password` | Change password and revoke sessions |
| `POST` | `/api/auth/password-reset/request` | Request a password-reset token |
| `POST` | `/api/auth/password-reset/confirm` | Confirm password reset |
| `POST` | `/api/auth/demo` | Optional demo login when explicitly enabled |

Send bearer access tokens as:

```text
Authorization: Bearer <access_token>
```

### Repository and reports

| Method | Endpoint | Authentication | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/analyze/upload` | Yes | Upload and analyze ZIP |
| `POST` | `/api/analyze/github` | Yes | Clone and analyze public GitHub repository |
| `GET` | `/api/github/metadata?url=...` | Yes | Retrieve public GitHub metadata |
| `GET` | `/api/analyses` | Yes | List recent reports owned by the user |
| `GET` | `/api/analyses/history` | Yes | Return compact report summaries |
| `GET` | `/api/analyses/{id}/status` | Yes | Return report status |
| `GET` | `/api/analyses/{id}` | Yes | Return complete owned report |
| `GET` | `/api/analyses/{id}/report/{json\|md\|html}` | Yes | Download a report |
| `GET` | `/api/analyses/{id}/generated-tests` | Yes | Download generated pytest file |
| `GET` | `/api/analyses/{id}/patches` | Yes | Download proposed patches |

Example authenticated ZIP request:

```powershell
$token = "<access_token>"
curl.exe `
  -H "Authorization: Bearer $token" `
  -F "file=@sample-repository.zip" `
  http://127.0.0.1:8000/api/analyze/upload
```

Example registration request:

```powershell
curl.exe `
  -H "Content-Type: application/json" `
  -d '{\"username\":\"developer\",\"password\":\"CodeGuard-123\"}' `
  http://127.0.0.1:8000/api/auth/register
```

Example login request:

```powershell
curl.exe `
  -H "Content-Type: application/json" `
  -d '{\"username\":\"developer\",\"password\":\"CodeGuard-123\"}' `
  http://127.0.0.1:8000/api/auth/login
```

## Analysis behavior

### Supported repository inputs

- `.zip` files containing source files.
- Public GitHub repositories cloned using HTTPS.
- Maximum default ZIP size: 50 MiB.
- Maximum default source-file count: 5,000.
- Maximum default expanded ZIP size: 200 MiB.
- Maximum supported source-file size: 1 MiB.

### Ignored repository entries

The repository processor excludes common generated, dependency, and hidden directories:

- `.git`
- `node_modules`
- `venv`
- `.venv`
- `__pycache__`
- `dist`
- `build`
- `.idea`
- Other hidden directories

### Finding model

Each finding contains:

- Stable finding ID.
- Category.
- Severity.
- Title.
- File path.
- Line number.
- Explanation.
- Original source line.
- Suggested fix.
- Confidence.

### LLM-assisted review

When `OPENAI_API_KEY` is configured:

- At most 20 findings are sent with limited source context.
- The configured OpenAI-compatible model reviews whether findings appear valid.
- The model may refine messages, suggestions, and confidence.
- It cannot mark a finding as newly valid or invent new findings.
- LLM failure does not stop static analysis.

When no API key is configured, the project remains fully local for static analysis.

## Authentication and authorization

The authentication implementation includes:

- Registration and login.
- PBKDF2-SHA256 password hashing with per-password salts.
- HS256 signed short-lived access JWTs.
- Rotating refresh sessions stored as SHA-256 hashes.
- Refresh-token rotation.
- Password-change session revocation.
- Password-reset session revocation.
- Account lockout after repeated failed login attempts.
- User ownership checks for every report and download.
- CORS restrictions.
- General and authentication-specific rate limiting.
- Request IDs and security headers.

### Password reset

Password reset tokens:

- Expire after 30 minutes.
- Are stored only by hash.
- Are one-time use.
- Revoke all refresh sessions after successful reset.
- Do not expose whether an account exists through the public response.

Email delivery is not included. A production deployment must integrate the reset request with a secure email or external identity provider.

### Demo login

The `/api/auth/demo` endpoint is disabled by default. Enable it only for local demonstration environments.

## Docker verification

The verification container is intentionally restrictive.

Restrictions include:

- `--network=none`
- `--pull=never`
- `--read-only`
- `--cap-drop=ALL`
- `--security-opt=no-new-privileges`
- `--pids-limit=64`
- `--memory=256m`
- `--cpus=1`
- 64 MiB `tmpfs`
- Repository mounted read-only.
- Generated-test directory mounted read-only.
- Pytest plugin autoload disabled.
- Per-run timeout.

Verification is unavailable if:

- Docker is not installed.
- Docker daemon is unavailable.
- The configured image is missing.
- The container cannot start.
- A repository or generated-test directory is invalid.
- Execution times out.

Timeout output is reported separately and never converted into a successful test result.

## Storage and privacy

By default, data is stored under `data/`.

```text
data/
  analyses/
    <analysis-id>/
      repository/
      modified-repository/
      reports/
  history.sqlite3
  auth.sqlite3
```

Important data classes:

- Uploaded repositories.
- Cloned public repositories.
- Modified repository copies.
- Reports.
- Generated tests.
- Proposed patches.
- Usernames and password hashes.
- Refresh-session hashes.
- Analysis ownership metadata.

Static analysis can operate locally. GitHub metadata and cloning require GitHub network access. Optional LLM review sends limited source context to the configured provider.

For sensitive repositories:

- Do not enable external LLM review.
- Restrict Docker access.
- Restrict report-data directory permissions.
- Encrypt persistent storage.
- Apply retention policies.
- Back up databases and data securely.
- Delete old analysis directories.

## Testing

Run backend tests:

```powershell
cd C:\Users\venka\OneDrive\Desktop\codeGuardAI\backend
.\.venv\Scripts\python.exe -m pytest -q
```

Backend tests cover:

- Authentication and authorization.
- Password complexity and lockout.
- Refresh-session rotation.
- Password change and reset.
- Report ownership.
- ZIP validation.
- Static analysis.
- Unified source parsing.
- Code-fixing behavior.
- Behavioral test generation.
- Docker restriction commands.
- Docker unavailable, failed, timed-out, and comparison states.

Build the frontend:

```powershell
cd C:\Users\venka\OneDrive\Desktop\codeGuardAI\frontend
npm run build
```

The frontend currently has no separate automated UI test suite.

## Project structure

```text
codeGuardAI/
  backend/
    app/
      agents/
        bug_detection.py
        security_analysis.py
        code_fixing.py
        test_generation.py
        llm_review.py
      api/
        routes.py
      models/
        schemas.py
      services/
        auth_service.py
        code_parser.py
        repository_processor.py
        analysis_service.py
        verification_engine.py
        report_generator.py
      main.py
      middleware.py
    tests/
      test_analysis.py
      test_verification_engine.py
    verification/
      Dockerfile
    requirements.txt
    .env.example
  frontend/
    src/
      components/
      services/
      App.jsx
      main.jsx
      styles.css
    package.json
  sample-repository/
    calculator.py
    test_calculator.py
  sample-repository.zip
  data/
  README.md
```

## Security considerations

Before production deployment:

1. Set a strong JWT secret.
2. Configure HTTPS and trusted CORS origins.
3. Use a reverse proxy for TLS termination.
4. Store refresh tokens in a secure cookie if moving to browser-only cookie authentication.
5. Integrate password reset email delivery.
6. Use external OAuth/MFA for enterprise identity requirements.
7. Back up the SQLite databases and `data/` directory.
8. Schedule analysis retention cleanup.
9. Do not expose the Docker socket to untrusted workloads.
10. Restrict container runtime privileges.
11. Review and rotate LLM API keys through a secret manager.
12. Replace SQLite with a managed database for multi-instance deployments.
13. Add centralized logging and metrics.
14. Add distributed rate limiting for horizontally scaled deployments.

This SQLite implementation is suitable for a local or single-instance deployment. It is not a complete horizontally scaled production identity platform.

## Known limitations

- Static analysis is heuristic and may produce false positives or miss vulnerabilities.
- Other languages receive structural parsing but not full semantic analysis.
- Java receives basic security pattern checks only.
- Dynamic SQL fixes are left for manual review.
- Behavioral test generation covers simple, inferable Python functions only.
- Test generation does not infer business requirements.
- PDF export is not implemented.
- Test coverage and code-quality scores are not implemented.
- Password-reset email delivery is not included.
- MFA and OAuth provider integration are not included.
- The app is synchronous; there is no queue or background analysis worker.
- Verification is optional and depends on Docker and a locally built image.
- SQLite persistence is local and not suitable for multi-node deployment without migration.
- The demo login endpoint is intentionally disabled by default.

## Troubleshooting

### Backend does not start

- Activate `.venv`.
- Install `backend/requirements.txt`.
- Confirm Python 3.10 or newer.
- Confirm `CODEGUARD_JWT_SECRET` is valid in production.
- Run from `backend` so `app.main:app` resolves.

### Frontend cannot call the API

- Confirm the backend is listening on port 8000.
- Confirm `VITE_API_URL` or the default API URL is correct.
- Confirm the frontend origin is in `CODEGUARD_CORS_ORIGINS`.
- Confirm the access token is present for protected endpoints.

### Docker reports unavailable

```powershell
docker info
docker image inspect codeguard-python-runner:3.12
docker build --pull -t codeguard-python-runner:3.12 -f backend\verification\Dockerfile backend\verification
```

Ensure Docker Desktop or the Docker daemon is running.

### Authentication is rejected

- Check the username and password.
- Check whether account lockout has activated.
- Check access-token expiration.
- Use `/api/auth/refresh` to rotate the session.
- Confirm `CODEGUARD_JWT_SECRET` has not changed across restarts.

### A report is not found

- Confirm the request uses the same authenticated account.
- Confirm the analysis ID is valid.
- Check whether the report data directory was moved or deleted.

### LLM review is unavailable

- Set `OPENAI_API_KEY`.
- Confirm `CODEGUARD_LLM_MODEL`.
- Confirm `CODEGUARD_LLM_BASE_URL`.
- Confirm network access to the OpenAI-compatible provider.
- Static findings remain available if LLM review fails.

## Version and status

- Backend API version: `2.0.0`.
- Frontend package version: `1.0.0`.
- Current status: complete end-to-end MVP and hardened single-instance architecture.
- Production identity, database, email, MFA, OAuth, distributed queue, and observability integrations are deployment-specific extensions rather than built-in requirements of this repository.
