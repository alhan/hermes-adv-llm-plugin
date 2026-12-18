# hermes-adv-llm-plugin

[![CI](https://github.com/alhan/hermes-adv-llm-plugin/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/alhan/hermes-adv-llm-plugin/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A [Hermes Agent](https://hermes-agent.nousresearch.com/docs) plugin that keeps expensive
reasoning out of the agent loop: the main agent compiles the context **once**, the plugin
sends **one stateless request** to a strong model under a task profile, validates the reply,
and returns token usage with the call's cost (provider-reported header/body, else the catalog
price). The strong model never joins the tool loop or the conversation state.

It also ships a `tool_execution` middleware, enabled by default, that answers `clarify`
questions automatically through a tiered ladder with a category gate and a per-session
budget (disable with `clarify_autoanswer.enabled=false`, see Configuration).

## What it gives you

- **`consult`** — analyse a compiled payload with one strong-model call.
  `payload_blocks` (`[{label, text}]` — data, not instructions), `profile`, optional
  `model`, `effort`, `target_tokens`, `max_output`. Returns JSON:
  `output` (text, or the parsed object in JSON mode; on invalid JSON or a schema mismatch
  the raw `text` is returned together with `validation_errors`), `pack_id`, `profile`, `usage`
  (`provider`, `model`, `input_tokens`, `output_tokens`, `cost_usd`, `tariff`), `budget`,
  `max_tokens`, `truncated`/`notice` when the output budget ran out.
- **`refine`** — another turn on the same `pack_id`; earlier turns are added to the context
  (v1 → critique → v2 loops, false-positive filtering).
- **clarify auto-answer middleware** — intercepts `clarify` before the form opens and tries
  `deepseek/deepseek-v4-pro` → `segmind/gemini-4-neon` → `segmind/claude-opus-5.5`
  (tiers 2 and 3 also list an OpenRouter fallback model). Only `teknik` (technical) questions can be answered
  automatically; `kisisel` / `riskli` / `eksik_bilgi` always go to the user. Fail-open,
  loop-safe (a question signature is auto-answered at most once per session), and capped by
  the session budget.
- **cost tracking** — every call records µUSD: response header → response body → catalog
  price table (with DeepSeek peak/off-peak tariff and holiday calendar).
- **budgets** — session cap `$2` by default for all paid calls; output budget
  `max_tokens = max(effort floor, 4 × target_tokens)` (medium 8k / high 16k / xhigh 32k).
- **consult archive** — every reply is also written to `docs/danisma/<date>_<profile>_<pack>.md`
  under the session cwd when available (fail-open; a failed archive never loses a paid turn).
  If replies can contain sensitive material, add `docs/danisma/` to that project's `.gitignore`.

## How a call flows

```
main agent ── consult(profile, payload_blocks, model?, effort?, target_tokens?)
                 ├─ renders blocks as data:      [label]\n<text> ...
                 ├─ builds the provider envelope: openai | anthropic | gemini
                 ├─ one HTTP POST (timeout 600 s)
                 ├─ validates JSON against the profile schema (local, fail-closed)
                 └─ returns {output | text + validation_errors, pack_id, usage, budget, archive?}

main agent ── refine(pack_id, question)  → same package, previous turns in context
```

Provider, URL, auth header, envelope format and `system` key all come from the catalog
(`catalog/models.json`) — code never branches on a model name. Adding a provider or a model
is a catalog row, not a code change. **No code is imported from other projects**; the catalog,
profiles and provider layer are self-contained in this repository.

## Install

Requires Hermes Agent `>= 0.21.5` (plugin runtime: Python stdlib + `requests`; if the Hermes
Python environment lacks `requests`: `python -m pip install requests` in that environment).

```bash
git clone https://github.com/alhan/hermes-adv-llm-plugin ~/.hermes/plugins/adv-llm
hermes plugins enable adv-llm
# restart the Hermes gateway so the plugin (and its middleware) is loaded
hermes plugins doctor ~/.hermes/plugins/adv-llm --ci   # optional: manifest + import + registration check
```

## Configuration

API keys are **not** stored in this repository. The plugin asks Hermes' secret scope
(`~/.hermes/.env`, mode 600) for the env var named in the catalog provider's
`auth.env`; a missing key fails closed with `eksik API anahtarı: <VAR>`.

Add only the lines you need to your existing env file — do not replace an existing
`~/.hermes/.env` (it already holds your other keys). Open it in an editor and append the
`KEY=value` lines (names match `.env.example`):

```bash
$EDITOR ~/.hermes/.env
# append, for example:
#   SEGMIND_API_KEY=<your-key>
#   DEEPSEEK_API_KEY=<your-key>
chmod 600 ~/.hermes/.env
```

| Env var | Provider | Notes |
|---|---|---|
| `SEGMIND_API_KEY` | `segmind` | required for every `segmind/*` model |
| `DEEPSEEK_API_KEY` | `deepseek` | required for `deepseek/*` (default profile model) |
| `OPENROUTER_API_KEY` | `openrouter` | optional, secondary fallback |
| `OPENAI_API_KEY` | `openai` | provider block exists; no models ship for it |
| `ANTHROPIC_API_KEY` | `anthropic` | provider block exists; no models ship for it |
| `GOOGLE_API_KEY` | `google` | provider block exists; no models ship for it |
| `LLAMA_SWAP_BASE_URL` | `llama-swap` | optional, default `http://localhost:11435` |

Plugin settings live in the Hermes config under `plugins.entries.adv-llm.settings`
(read live on every call):

```bash
hermes config set plugins.entries.adv-llm.settings.clarify_autoanswer.enabled false
hermes config set plugins.entries.adv-llm.settings.clarify_autoanswer.budget_usd 1.0
```

Default `clarify_autoanswer`: `enabled: true`, `budget_usd: 2.0`, `effort: medium`,
`tiers: [[deepseek/deepseek-v4-pro], [segmind/gemini-4-neon, openrouter/gemini-4-neon],
[segmind/claude-opus-5.5, openrouter/claude-opus-5.5]]`.

## Quick start

After the gateway restart, ask Hermes in chat to run the `consult` tool:

```
consult(profile="prompt_refine",
        payload_blocks=[{label: "task", text: "Tighten this paragraph."},
                        {label: "document", text: "..."}])
```

Abridged example response (tokens and cost illustrative):

```json
{
  "output": "...",
  "pack_id": "9f3c1a2b4d5e",
  "profile": "prompt_refine",
  "usage": {"provider": "deepseek", "model": "deepseek/deepseek-v4-pro",
            "input_tokens": 812, "output_tokens": 240,
            "cost_usd": 0.00101, "tariff": "off_peak"},
  "budget": {"budget_usd": 2.0, "spent_usd": 0.00101, "remaining_usd": 1.99899},
  "max_tokens": 8000
}
```

Follow up on the same package with `refine(pack_id="9f3c1a2b4d5e", question="...")`.

## Models

22 models across 4 active providers, all defined in `catalog/models.json`
(`$/1M tokens`, in/out). `effort` is only sent where the catalog lists allowed values.
`Alias` is a short label for prompts and notes — the plugin does not resolve aliases:
the `model` parameter takes the full catalog id (e.g. `segmind/gpt-6-astra`, not `astra`).

### Segmind (`SEGMIND_API_KEY`) — 11 models

| Model id | Alias | Effort | $/1M in / out | Live status |
|---|---|---|---|---|
| `segmind/claude-opus-5.5` | `opus` | low…max | 5 / 25 | **verified** — `test_repair` call $0.2712 (2026-10-08); clarify tier-3 |
| `segmind/claude-sonnet-5.5` | `sonnet` | low…max | 2.5 / 12.5 | **verified** — `compliance_check` consult + refine $0.1988 (2026-10-08) |
| `segmind/gpt-6-astra` (api `gpt-6.3-astra`) | `astra` | low…xhigh | 8.4 / 42 | **verified** — consult, 3,790 in / 5,004 out, $0.2499 (2026-12-18) |
| `segmind/gemini-4-neon` | `neon` | low…xhigh | 3.75 / 18.75 | **verified** — clarify tier-2 auto-answer (2026-12) |
| `segmind/gpt-5.5` | `gpt55` | none…xhigh | 6.25 / 37.5 | smoke 200 OK (2026-12-10) |
| `segmind/gpt-5.4-nano` | `gpt54nano` | none…xhigh | 0.25 / 1.56 | smoke 200 OK (2026-12-10) |
| `segmind/gpt-5-nano` | — | minimal…high | 0.07 / 0.5 | smoke 200 OK (2026-12-10) |
| `segmind/gemini-3.8-flash` | — | low…high | 0.94 / 4.69 | smoke 200 OK (2026-12-10) |
| `segmind/gemini-4-carbon` | `carbon` | low…high | 2.5 / 12.5 | smoke 200 OK (2026-12-10) |
| `segmind/gemini-4-hydrogen` | `hydro` | low…xhigh | 1.88 / 9.38 | smoke 200 OK (2026-12-10) |
| `segmind/glm-5.2` | `glm` | none…max | 0.61 / 1.93 | smoke 200 OK (2026-12-10) |

### DeepSeek (`DEEPSEEK_API_KEY`) — 2 models

| Model id | Alias | $/1M off-peak in / out | $/1M peak in / out | Live status |
|---|---|---|---|---|
| `deepseek/deepseek-v4-pro` | `dsp` | 0.66 / 1.98 | 1.32 / 3.96 | **verified** — `test_repair` $0.0334; `project_review` $0.0777 (2026-12-11); clarify tier-1; default model for every profile except `medical_consult` |
| `deepseek/deepseek-flash` | `dsf` | 0.15 / 0.6 | 0.3 / 1.2 | catalog only (no plugin call recorded) |

Peak windows are weekdays 01–04 and 06–10 UTC plus the Chinese public holidays listed in the
catalog. `tariff` is recorded per call as `peak` or `off_peak`.

### OpenRouter (`OPENROUTER_API_KEY`) — 8 models, catalog only

`claude-opus-5.5`, `claude-sonnet-5.5`, `gpt-6.2-astra`, `gpt-5.5`, `gemini-4-carbon`,
`gemini-4-hydrogen`, `gemini-4-neon`, `glm-5.4`. Defined as a secondary provider (no `alias`,
no `effort` — OpenRouter rejects the `effort` field). **Not verified live**: the reference
setup has no credit balance on OpenRouter. Two of the eight (`openrouter/gemini-4-neon`,
`openrouter/claude-opus-5.5`) also sit in the default clarify fallback ladder (tiers 2 and 3);
the other six are catalog-only.

### Local (`llama-swap`, no auth) — 1 model

| Model id | Alias | $/1M | Live status |
|---|---|---|---|
| `local/medgemma-2-26b` (api `MedGemma2-26B-A4B-q8-262k`) | `medgemma` | 0 / 0 | **verified live** (2026-12-13) against a local llama-swap server; text profiles only (no `response_format`), reasoning output lands in `reasoning_content` |

Point it at your server with `LLAMA_SWAP_BASE_URL` (default `http://localhost:11435`);
the URL is also settable per provider in the catalog (`base_url`).

## Profiles

11 task profiles in `profiles/profiles.json` — each carries the system prompt, the output
contract (text or JSON schema) and defaults (`model`, `effort`, `max_input_chars`,
`output_target_tokens`). Prompts are written in Turkish; replies follow the prompt language.

| Profile | Output | Default model | Expected blocks |
|---|---|---|---|
| `security_audit` | JSON findings | `deepseek/deepseek-v4-pro` | code / diff |
| `prompt_refine` | text | `deepseek/deepseek-v4-pro` | task + document |
| `research_synthesis` | JSON | `deepseek/deepseek-v4-pro` | N source blocks |
| `compliance_check` | JSON | `deepseek/deepseek-v4-pro` | `rules` + `document` |
| `test_repair` | JSON | `deepseek/deepseek-v4-pro` | `rules` + `report` + `test` |
| `code_authoring` | JSON | `deepseek/deepseek-v4-pro` | `task` + `context` + `spec` |
| `code_patch` | JSON | `deepseek/deepseek-v4-pro` | `task` + `context` + `file` (+ `spec`) |
| `decision` | JSON | `deepseek/deepseek-v4-pro` | `task` + `context` |
| `clarify_answer` | JSON | `deepseek/deepseek-v4-pro` | questions (+ choices) |
| `project_review` | JSON | `deepseek/deepseek-v4-pro` | `baglam` + `kod` + `testler` + `veri` + `dokumanlar` |
| `medical_consult` | text | `local/medgemma-2-26b` | `soru` + `vaka` (+ `kaynak`) |

## Tests

Offline (no network): stdlib `unittest`, HTTP is mocked.

```bash
cd ~/.hermes/plugins/adv-llm
python -m unittest discover -s tests -t .
# Ran 165 tests — OK
```

`hermes plugins doctor ~/.hermes/plugins/adv-llm --ci` → `adv-llm 0.5.0 (standalone)`,
2 tool(s) registered, import and registration OK.

## Repository layout

| Path | What it is |
|---|---|
| `__init__.py` | plugin entry: `register(ctx)` — 2 tools + `tool_execution` middleware |
| `tools.py`, `schemas.py` | `consult` / `refine` handlers and their JSON schemas |
| `clarify_middleware.py` | clarify auto-answer (tier ladder, category gate, budget, loop guard) |
| `catalog/models.json` | providers + model catalog (URL, auth env, effort set, pricing) |
| `profiles/profiles.json` | task profiles (system prompt, output schema, defaults) |
| `core/` | registry, envelope, http, cost, budget, tokens, packs, archive, jsoncheck |
| `providers/__init__.py` | single stateless POST path for any provider row |
| `tests/` | offline unit tests |
| `.github/` | CI (unit tests on push/PR), issue forms, PR template, Dependabot |
| `docs/` | internal project notes (not part of the public snapshot) |

## Limitations

- No streaming; one request, one response.
- The plugin does not register a model provider with Hermes (by design) — it is a consult
  channel, not a chat model.
- Clarify auto-answer only sees the question and its choices, not the conversation; every
  decision is recorded with a rationale in the plugin state (`autoanswer` audit log).
- Output budget is a ceiling: `truncated: true` + a notice tells you to `refine` with a
  larger `target_tokens`.
- Prices are catalog data; verify them against the provider when they matter.

## Project links

[CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md)

## License

MIT — see [LICENSE](LICENSE).
