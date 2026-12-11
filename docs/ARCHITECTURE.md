# Orange Architecture & Technical Breakdown

Orange now also supports direct cloud media APIs. `media_providers.py` registers
ComfyUI and cloud adapters; existing tools default to ComfyUI. `media_jobs.py`
owns durable cloud jobs, local outputs, and restart recovery, while the ComfyUI
adapter retains the existing workflow/routing engine described below. Both paths
share Generate, SSE status, output endpoints, Gallery, and the usage database.
`media_cloud.py` implements xAI, Runway, and fal request contracts;
`media_downloads.py` validates delivery hosts and bounds downloads without
forwarding API credentials. Remote task handles resume through GET-only polling.
See [API Providers](API_PROVIDERS.md) for model contracts, configuration, storage,
security, and extension details.

Orange is a deliberately small web frontend for **ComfyUI**. Its job is not to recreate the ComfyUI editor. It turns engineer-built API workflows into simple tools for people who should not need to understand nodes, models, samplers, or backend topology.

## Product Boundary

Orange separates **workflow engineering** from **generation UX**.

### Keep inside the ComfyUI workflow

- model/checkpoint choice
- sampler and scheduler
- steps, CFG/guidance, denoise
- LoRAs and strengths
- negative conditioning
- ControlNet/adapter internals
- custom-node tuning
- implementation-specific video/audio settings
- other values the workflow engineer can decide once

### Expose through Orange only when it is a real user decision

- prompt
- image/reference image
- optional first-frame or second reference image, with automatic workflow selection
- curated aspect ratio/resolution
- curated video length choices
- Generate
- the appropriate output presentation

`nodeMapping` is a curated product API, not an unfinished generic schema.

> Smarter internals, simpler surface.

## High-Level Runtime

```text
Browser
  |
  | semantic inputs only
  v
FastAPI / Orange
  |
  +-- first-run onboarding
  +-- curated workflow packs
  +-- config + tool mapping
  +-- workflow assets
  +-- workflow compatibility cache
  +-- backend health/load routing
  +-- safe submission/failover
  +-- usage/job database
  |
  v
Selected ComfyUI backend
  |
  +-- /object_info
  +-- /system_stats
  +-- /upload/image
  +-- /prompt
  +-- /queue
  +-- /history
  +-- websocket progress
```

The selected backend is recorded with each generation so status and output retrieval continue talking to the machine that actually accepted the job.

## Project Structure

```text
Orange/
├── app/
│   ├── main.py
│   ├── api/
│   │   ├── setup.py                   # first-run setup and pack onboarding
│   │   ├── generation_v2.py           # active safe /api/generate route
│   │   ├── generation_debug.py        # diagnostic prompt submission tracing
│   │   ├── outputs.py                 # normalized output retrieval & sandboxed serving
│   │   ├── status.py                  # queue/progress/status handling
│   │   ├── preflight.py               # workflow/backend compatibility API
│   │   ├── backend_status.py          # backend health surface
│   │   ├── workflow_assets.py         # fixed workflow asset API
│   │   ├── workflows.py               # workflow upload/deletion & config endpoints
│   │   ├── workflow_pack_admin.py     # curated workflow pack install jobs & activation
│   │   ├── media_providers.py         # cloud media provider credential & discovery API
│   │   ├── managed_runtime.py         # managed ComfyUI lifecycle status API
│   │   ├── managed_prompt_enhancer.py # managed local Gemma 4 runtime API
│   │   ├── personalization.py         # theme/branding/sign-in API
│   │   ├── llm_api.py                 # hardened LLM/prompt-enhancement routes
│   │   ├── db_admin.py                # SQLite backup/restore
│   │   ├── team.py                    # Team accounts, OIDC, budgets, history, storage & gallery
│   │   └── admin.py                   # admin config/analytics/system endpoints
│   └── core/
│       ├── access.py                  # access modes (Local/Open LAN/Team), sessions & job ownership
│       ├── listener.py                # listener config (runtime/listener.json) & bind policy
│       ├── team.py                    # Team roles, users, invites, password resets & cleanup
│       ├── team_directory.py          # searchable/filterable/paginated account directory
│       ├── team_tools.py              # teams/groups, global availability & per-account overrides
│       ├── oidc.py                    # OpenID Connect (PKCE S256, RS256) & single-use invites
│       ├── budgets.py                 # monthly workspace/member USD budgets & reconciliation
│       ├── analytics.py               # role-scoped Team activity & gallery queries
│       ├── comfy_archive.py           # background ComfyUI output archiving & storage stats
│       ├── history_privacy.py         # Owner history-saving toggle, 24h TTL & history deletion
│       ├── onboarding.py              # fresh-install state and install-mode detection
│       ├── workflow_packs.py          # dependency manifests, hardware selection, materialization
│       ├── backends.py                # health, queue-aware selection, compatibility cache
│       ├── preflight.py               # workflow/object_info validation
│       ├── model_bindings.py          # portable model resolution and backend bindings
│       ├── video_controls.py          # duration conversion and optional-input variants
│       ├── submission.py              # safe Comfy request classification
│       ├── workflow_assets.py         # managed fixed-image discovery/storage
│       ├── outputs.py                 # output normalization & metadata scrubbing helpers
│       ├── media_providers.py         # cloud media provider catalog & validation
│       ├── media_cloud.py             # native cloud provider adapters
│       ├── media_aggregators.py       # capability-aware aggregator adapters (OpenRouter, etc.)
│       ├── media_downloads.py         # safe cloud media download & host validation
│       ├── media_jobs.py              # SQLite-backed async cloud media job manager
│       ├── media_provider_config.py   # server-side cloud/model provider credentials
│       ├── huggingface.py             # Hugging Face credential & download integration
│       ├── civitai.py                 # Civitai credential & download integration
│       ├── config.py                  # config/default merging and workflow loading
│       ├── config_validation.py       # config validation & reserved filename protection
│       ├── database.py                # usage/job SQLite storage, WAL mode & migrations
│       ├── personalization.py         # personalization validation/persistence
│       ├── public_config.py           # safe public config projection
│       ├── llm.py                     # multi-provider async LLM client
│       └── rate_limit.py              # request & failed-login rate limiting helpers
├── workflow-packs/                    # curated pack manifests
├── scripts/
│   ├── run_orange.py                  # cross-platform launcher reading listener settings
│   ├── team_owner.py                  # headless Team owner setup and host recovery
│   └── verify_comfyui_runtime.py      # managed ComfyUI runtime check
├── static/
│   ├── setup.html / setup.js          # first-run browser wizard
│   ├── index.html / app.js / generation-workspace.css
│   ├── admin.html / admin.js
│   ├── team.html / team.js / team.css # Team login, Account Management, Teams & Budgets
│   ├── team-history.js / team-history.css # Generate "My generation history" drawer
│   ├── general-settings.js            # tabbed General Settings & System listener UI
│   ├── media-providers.js             # cloud/model API Keys UI
│   ├── managed-comfyui.js             # managed ComfyUI card (Admin → Backends)
│   ├── managed-prompt-enhancer.js     # managed Gemma 4 install/removal UI
│   ├── tool-input-editor.js           # shared input/mode configuration
│   ├── tool-config-layout.js          # Overview / Inputs / Check & save
│   ├── model-bindings.js              # backend model-location controls
│   ├── preflight.js
│   ├── backend-status.js
│   ├── workflow-assets.js
│   ├── personalization.js
│   ├── theme-runtime.js
│   ├── theme-effects.js
│   ├── tailwind.min.js / lucide.min.js / wavesurfer.min.js # vendored offline libs
│   ├── themes/presets.json
│   └── theme-assets/
├── workflows/
│   ├── defaults/                      # tracked curated/default workflows
│   ├── prompts/
│   ├── branding/
│   ├── personalization.json
│   └── workflows-config.json          # active local configuration
├── tests/
├── run.bat
├── run.sh
└── requirements.txt
```

`app/main.py` registers the active hardened routers for `/api/generate`, `/api/output`, `/api/enhance-prompt`, `/api/admin/llm/models`, and `/api/admin/db/*` (legacy shadowed routes have been removed). Route-precedence regression tests protect these active paths against accidental fallback.

## First-Run Onboarding

A genuinely fresh install is marked setup-pending and redirects `/` and `/admin` to `/setup`.

Existing installations are migrated as already configured so upgrading Orange does not unexpectedly replace active configuration or force the administrator through onboarding again.

Fresh setup is localhost-only by default. `ORANGE_ALLOW_REMOTE_SETUP=1` can allow the setup API from a trusted Open LAN deployment. `scripts/run_orange.py` applies saved listener settings from `runtime/listener.json` (or `ORANGE_ACCESS_MODE` / `ORANGE_PORT` / `ORANGE_ALLOW_LAN_HTTP=1` before settings are saved). It binds to the LAN in Open LAN mode and uses loopback in Local mode or in Team mode with direct LAN HTTP disabled.

The wizard:

1. connects to ComfyUI
2. verifies `/object_info`
3. reads `/system_stats`
4. detects/accepts a writable model location when available
5. lets the administrator choose any curated packs, or skip them entirely
6. materializes hardware-selected model filenames into active workflow copies for selected packs
7. runs Workflow Preflight
8. only exposes packs that are routable
9. creates the administrator password
10. enters the normal Generate UI, or Admin when no tools were selected

A fresh process initially receives a random bootstrap Admin credential, so new deployments do not expose the historical tracked `orangeadmin` template value as a usable first-run secret.

## Access Modes and Team Accounts

`app/core/access.py` and `app/core/listener.py` implement three access modes (`local`, `open-lan`, and `team`), configured via **Admin → General Settings → System** and stored in `runtime/listener.json` for `scripts/run_orange.py`:

- **Local** — loopback-only listener for single-machine use.
- **Open LAN** — shares Generate on a trusted private network using a 30-day browser cookie (`runtime/job-access.db`) so guests only see their own jobs and outputs. Tool availability, prompt enhancement, and custom DNS hosts are controlled with `ORANGE_LAN_TOOLS`, `ORANGE_LAN_PROMPT_ENHANCEMENT`, and `ORANGE_LAN_HOSTS`.
- **Team** — uses authenticated accounts (`owner`, `operator`, `member`), server-side sessions, invite links, password resets, and `python -m scripts.team_owner` for headless owner bootstrap or recovery.

Team subsystems persist state in `runtime/job-access.db` (WAL-backed) alongside `runtime/comfy-media/`:

- **OIDC SSO (`app/core/oidc.py`)** — optional OpenID Connect confidential web client (`S256` PKCE, `RS256` ID tokens, single-use organization invites, and account linking/unlinking) for HTTPS deployments behind a trusted reverse proxy (`ORANGE_TEAM_ORIGIN`, `ORANGE_TEAM_PROXY_IPS`).
- **Teams and tool policies (`app/core/team_tools.py`, `app/core/team_directory.py`)** — workspace-wide tool toggles, team/group memberships, per-account allow/deny overrides, and a searchable, filterable, sortable paginated Account Management directory.
- **Monthly API budgets (`app/core/budgets.py`)** — workspace and per-member monthly USD limits reset on UTC month boundaries, with pre-dispatch reservation, provider-reported cost reconciliation, and immediate release when local validation or pre-dispatch rejection fails before execution.
- **ComfyUI archiving & history privacy (`app/core/comfy_archive.py`, `app/core/history_privacy.py`, `app/core/analytics.py`)** — background output archiving under `runtime/comfy-media/` governed by per-backend storage policy (**Save a copy in Orange** vs **Keep files on the backend**), Owner history-saving toggles under **Admin → Storage** (with a 24-hour temporary retrieval window when disabled), opt-in generation history deletion (individual deletion and clearing own history in **My generations** / **Gallery**), full Orange-side asset purge on user removal, and role-scoped Staff Analytics & Gallery views.

For Team jobs, Orange assigns `filename_prefix` on the submission copy to save media under `Orange/<job-id>/` on the ComfyUI backend. The media and archive paths require remote file references to belong to that folder. Existing Orange archives can serve files directly. The background worker checks completion for jobs with saved history under either storage policy and copies files only when archiving is enabled for the backend.

## Curated Workflow Packs

Orange's curated packs package known-good ComfyUI API workflows together with their Orange mapping and model dependency metadata.

Current curated packs are:

- **Z-Image Turbo** — recommended starter text-to-image
- **Krea 2 Turbo** — advanced text-to-image; intentionally keeps `wan_2.1_vae.safetensors`
- **Klein 9B Turbo** — instruction-based editing with an optional second reference
- **SeedVR2 7B Upscale** — native-node SeedVR2 image upscaling
- **LTX 2.5 Video** — text or first-frame video with synchronized audio and duration choices
- **Qwen Image 2.1 Turbo Edit** — eight-step editing with a texture-fix VAE and optional reference
- **MOSS-Image** — SFT text-to-image generation, including posters and lettering

All curated packs are optional. A fresh install can finish setup without installing any of them.

The pack system does not make Orange a generic model manager. It only installs the dependencies declared by curated Orange tools when Orange has filesystem access to that backend's model storage.

### Hardware-aware model selection

During browser onboarding and Admin pack installation, `app/core/workflow_packs.py` reads normalized information from ComfyUI `/system_stats`, including device name/type, VRAM, ComfyUI version, and PyTorch version.

The current policy is conservative:

- supported modern NVIDIA/CUDA + ComfyUI builds prefer published **INT8 ConvRot** variants
- larger models fall back to tested **FP8** variants when INT8 is not selected
- **BF16/FP16** is used where the pack provides it and available memory makes the higher-precision option reasonable
- AMD/ROCm currently avoids automatic INT8 ConvRot selection and uses the pack's tested FP8/BF16/FP16 fallback

Variant selection is per dependency; not every model family publishes every precision.

Orange rewrites only model filename fields explicitly declared by the pack manifest. Known-good graph decisions remain intact.

See [WORKFLOW_PACKS.md](WORKFLOW_PACKS.md) for the pack format and maintainer workflow.

## Per-Backend Model Storage

A configured ComfyUI server may include an optional `modelsRoot` path.

This path means Orange can write model files for that backend. It can point at:

- local `ComfyUI/models`
- Stability Matrix model storage
- a Pinokio-managed ComfyUI model directory
- a writable network/shared model directory

Remote backends without an accessible filesystem path remain fully usable for health checks, Preflight, routing, and generation. Orange simply does not claim it can install missing models there.

## Generation Pipeline

The active submission path is `app/api/generation_v2.py`.

### 1. Resolve tool and workflow

Orange loads the tool configuration and automatically selects its base or alternate workflow from the presence of an optional first or second image. It then loads that graph and its complete `nodeMapping`. It calculates a **workflow compatibility key** from the workflow filename, workflow JSON, and mapping. Changing the workflow or mapping changes the key.

### 2. Validate/read user inputs once

Uploaded images are validated for type/size/content and read into bytes before backend selection. A retry therefore does not depend on an already-consumed upload stream.

A random seed is also generated once per Orange request. If failover occurs, the retry keeps the same seed rather than silently becoming a different creative request.

### 3. Select a backend

`app/core/backends.py` maintains lightweight state for configured ComfyUI servers:

- health
- running and pending queue counts
- probe latency
- configured priority
- short-lived Orange active-request reservations
- consecutive failures/circuit state
- per-workflow compatibility learned from Preflight

Healthy compatible candidates are scored primarily by effective queue depth, then configured priority, latency, and URL for deterministic tie-breaking.

The short-lived `active_requests` reservation bridges the gap between Orange accepting a request and ComfyUI's next `/queue` response, reducing burst pileups on one apparently empty backend.

### 4. Resolve models and stage media

Orange starts every backend attempt from a fresh deep copy of the base workflow. `app/core/model_bindings.py` resolves model selectors against that backend's `/object_info` loader inventories: a saved backend binding, an exact path, or a unique exact filename. Missing or ambiguous files block that backend before media upload/submission. Similar filenames and alternate precisions are not substituted.

Bindings are keyed by normalized backend URL and model category/filename, and stored atomically in `workflows/.runtime/model-bindings.json`. They never rewrite shared workflow files. Preflight and library scans use the same resolver and refresh inventories; generation caches inventory for up to 60 seconds. Scans/binding saves invalidate routing compatibility, and negative compatibility expires after 60 seconds.

- **Workflow Assets** are Orange-managed fixed files required by unmapped image nodes. They are uploaded to the backend chosen for the attempt.
- **User images** are uploaded to that same backend.
- The workflow is rewritten with backend-side filenames.

Backend-specific filenames from a failed attempt never leak into the next attempt.

### 5. Apply semantic mappings

Orange patches only supported semantic inputs: prompt, image(s), dimensions, seed, and similar first-class concepts.

### 6. Submit safely

`app/core/submission.py` classifies failures based on whether retrying can be done without risking duplicate work.

Examples:

- connection failure before submission: retryable, backend health failure
- backend HTTP 5xx: retryable, backend health failure
- explicit workflow rejection/4xx: one inventory refresh can retry the same backend if model paths changed; otherwise safe failover can try another backend, without marking the server globally unhealthy
- read timeout after a request may have been accepted: not blindly retried because a second submission could duplicate the generation

A successful response must contain a `prompt_id`.

### 7. Persist backend ownership

The accepted `prompt_id` and final backend URL are written to SQLite. Later status/output calls use that association instead of assuming the first configured ComfyUI server owns the job.

## Workflow Preflight and Compatibility Routing

`app/core/preflight.py` validates Orange's local workflow/mapping and queries each reachable backend's `object_info` to compare the workflow with actual backend capabilities.

It detects issues such as:

- UI-format JSON instead of API-format JSON
- mapped node IDs/fields that do not exist
- missing custom-node classes
- missing required inputs
- enumerated values/models unavailable on a backend
- unmanaged image inputs
- managed Workflow Assets that Orange will supply

### UI severity is not routing eligibility

A backend can be healthy but unable to run one workflow.

Missing or ambiguous models are workflow errors (`model_missing` / `model_ambiguous`); an unavailable non-model enum can remain a yellow `value_unavailable` warning. Both exclude that backend for this workflow while leaving server health separate.

```text
Backend 1: healthy, missing model X  -> model_missing, not routable for Workflow A
Backend 2: healthy, has model X      -> routable for Workflow A
```

Backend 1 can still run other workflows.

Curated pack installers use this same Preflight gate before adding a pack as an active tool.

## Backend Health vs Workflow Failure

These concepts remain separate:

- **Health failure** — server/network appears unavailable or failing generally
- **Workflow incompatibility** — backend cannot satisfy one workflow
- **Submission rejection** — may reveal incompatibility not known from cached Preflight data

A workflow-specific rejection can fail over without poisoning the backend's global health state.

## Status and Output Handling

`app/api/status.py` combines ComfyUI queue/history/websocket information into user-facing generation status.

The output layer normalizes image, video, audio, and text results. When `scrubMetadata` is enabled (the default), Orange strips embedded metadata from images (preserving animation), clears MP4 metadata boxes, and uses FFmpeg for other supported audio/video containers before serving or archiving outputs. Served image endpoints enforce a raster-only allowlist (blocking SVG responses) and set `X-Content-Type-Options: nosniff` and `Content-Security-Policy: default-src 'none'; sandbox`.

Because Orange stores the backend that accepted each prompt, status and output retrieval can target the correct ComfyUI machine in a multi-backend deployment.

## Workflow Assets

Fixed reference images are deployment-owned assets, not fake user uploads.

The subsystem namespaces files by workflow so identically named assets from different tools do not collide. During submission, Orange discovers managed asset references, uploads each file once per backend attempt, and rewrites every matching workflow input.

Mapped user-image nodes are excluded from static-asset discovery.

## Configuration and User-Owned State

Tracked defaults live in `workflows/defaults/`. Active local configuration lives in `workflows/` and remains separate so updates do not overwrite deployment-specific state.

Examples include:

- `workflows/workflows-config.json`
- active materialized workflow copies
- `workflows/prompts/`
- `workflows/personalization.json`
- `workflows/branding/`
- Workflow Assets
- `workflows/.runtime/model-bindings.json`

Configuration validation rejects malformed backend URLs, unsafe workflow paths, duplicate tool IDs, invalid mappings, and other broken shapes.

## Database Reliability

Orange uses SQLite for two local databases: `usage_logs.db` for generation/usage records and cloud media jobs, and `runtime/job-access.db` for access-control ownership, Team accounts, sessions, OIDC identities, teams/tool policies, and monthly API budgets.

Both databases use WAL mode and additive schema migrations. Backup uses SQLite's backup API to produce a transactionally consistent, self-contained file rather than copying a live WAL-backed database blindly.

Restore requires the cloud queue to be idle. The job manager blocks new cloud submissions and download retries while the worker validates the upload, stores a pre-restore backup under `runtime/db-backups/`, restores through SQLite, and reapplies additive migrations for older backups. Validation rejects SQLite triggers, views, and virtual tables.

Optional usage retention can be controlled with `ORANGE_USAGE_RETENTION_DAYS`; `0` keeps records indefinitely.

## LLM Prompt Enhancement

Prompt enhancement is optional and intentionally separate from generation routing.

`app/core/llm.py` supports Orange's managed local Gemma 4 runtime (`managed`), direct cloud providers (Google, OpenAI, OpenRouter, Venice, xAI, Anthropic via centralized API Keys), and OpenAI-compatible local servers (Ollama, LM Studio, llama.cpp). Provider validation blocks link-local, unspecified, or malformed base URLs, restricts server environment API keys (`OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`) strictly to official HTTPS provider endpoints (never custom `baseUrl`s), and avoids leaking keys in provider errors. Local/self-hosted prompt enhancers work automatically across Local, Open LAN, and Team modes, while cloud prompt enhancement is opt-in for Open LAN and Team via `llm.allowShared` (or `ORANGE_LAN_PROMPT_ENHANCEMENT=1` in Open LAN).

Tool-specific and global prompt files use a tracked-default/local-override pattern so Git updates do not overwrite deployment-specific prompts.

## Personalization

Personalization changes presentation without changing the generation contract.

Built-in themes are defined in `static/themes/presets.json`. Mascot/head variants are explicit editable SVG files under `static/theme-assets/logos/`.

White-label state is stored under `workflows/personalization.json` and `workflows/branding/` so application updates do not overwrite deployment branding.

A small pre-paint bootstrap prevents a flash of Classic styling when reloading under another theme.

See [PERSONALIZATION.md](PERSONALIZATION.md).

## Frontend

The user interface remains vanilla HTML/JavaScript with locally vendored libraries (`tailwind.min.js`, `lucide.min.js`, `wavesurfer.min.js`) and local font assets so Orange runs completely offline with zero external CDN requests. Tailwind's browser-build warning remains known console noise; replacing it with compiled CSS would be a separate frontend build-system migration.

The generator remains intentionally small even as Admin/operations code grows.

## Deployment

### Manual/GitHub

`run.bat` and `run.sh`:

1. ensure Python/venv availability
2. create the Orange virtual environment on first run
3. hash `requirements.txt`
4. resync dependencies only when that hash changes
5. launch Uvicorn using the saved access mode and port, with Open LAN mode on port `7070` by default
6. watch `RESTART_REQUIRED` so an Admin-triggered restart can relaunch cleanly

They no longer run a separate terminal model-downloader prompt. Fresh model/tool onboarding happens in the browser wizard.

Set `ORANGE_VERBOSE_LOGS=1` to enable normal Uvicorn access logging during troubleshooting.

### Pinokio

The companion `orange-pinokio` repository supports:

- **Orange + ComfyUI** — installs a managed local ComfyUI and starts both processes together
- **Orange Only** — installs Orange for an existing ComfyUI deployment

The managed installer passes known ComfyUI/model paths to Orange but intentionally does not pre-download one fixed Z-Image model precision. Orange starts ComfyUI, reads `/system_stats`, and uses the same hardware-aware pack selection as manual installs.

Pinokio is an enhanced deployment mode, not an Orange runtime dependency.

## Testing Strategy

CI runs on Python 3.10 and 3.12 (with Node.js checks) and verifies:

- Python compilation
- JavaScript syntax across all non-minified `static/*.js`
- offline frontend asset compliance (no external `http(s)://` script/link asset tags in `static/*.html`)
- theme and every workflow-pack manifest JSON
- Node frontend tests (`tests/test_tool_input_editor.cjs`, `tests/test_setup_frontend.cjs`)
- Python unit/regression tests

Coverage includes onboarding migration/security, access modes and listener config, Team accounts/roles/directory/teams, OIDC SSO, monthly API budgets and pre-dispatch reservation release, ComfyUI output archiving, history privacy, Staff Analytics & Gallery, cloud media providers/redaction/downloads, workflow-pack catalog and precision selection, pack materialization, Admin pack installation, Krea's intentional Wan VAE, SeedVR2 native nodes, configuration safety, SQLite backup/restore, output normalization/sandbox headers, LLM validation, personalization, Preflight semantics, workflow assets, backend scoring/compatibility, route precedence, submission retry safety, and two-backend generation failover.

## Development Direction

Orange should continue to be dogfooded before broadening the feature set.

Favor:

- better onboarding and Admin diagnostics
- clearer dependency explanations
- operational reliability
- status/history correctness
- targeted compatibility improvements

Avoid turning Orange into a generic node-control or model-management surface. The fastest way to make the product harder to operate is to push workflow-engineering decisions back onto ordinary users.
