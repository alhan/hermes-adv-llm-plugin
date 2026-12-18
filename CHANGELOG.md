# Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.0.0/); versioning follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.5.0] — 2026-12-18

### Added
- Model aliases (`alias` field) in the catalog as short labels for prompts and notes:
  `opus`, `sonnet`, `astra`, `gpt55`, `gpt54nano`, `carbon`, `hydro`, `neon`, `glm`, `dsp`,
  `dsf`. The plugin does not resolve aliases — the `model` parameter takes the full id.
- `base_url_env` provider field: the base URL can come from a Hermes secret/env var
  (`llama-swap` → `LLAMA_SWAP_BASE_URL`, default `http://localhost:11435`).
- `local/medgemma-2-26b` model (alias `medgemma`) and the `medical_consult` profile.
- `project_review` profile; `code_authoring`, `code_patch`, `decision` profiles (code
  delegation).
- OpenRouter provider + 8 flagship models (no `effort`, vendor-prefixed `api_model`).
- Native OpenAI / Anthropic / Google provider rows (no models ship for them).
- `README.md`, `.env.example`, `LICENSE` (MIT), this changelog.

### Changed
- Default model for every profile except `medical_consult`: `deepseek/deepseek-v4-pro`.
- Native Google gemini envelope sends the output limit as `generationConfig.maxOutputTokens`
  (Segmind's wrapped gemini envelope keeps the top-level `max_tokens`).
- `segmind/gpt-6-astra` maps to `gpt-6.3-astra`, effort `low/medium/high/xhigh`,
  pricing $8.4 / $42 per 1M tokens.
- Segmind gemini envelope wraps the body in `messages` (`gemini_wrapper` provider field);
  native Google is not wrapped.
- DeepSeek peak/off-peak tariff and holiday calendar.

## [0.4.0] — 2026-12-11

### Added
- Consult archive: every reply written to `docs/danisma/<date>_<profile>_<pack>.md`
  under the session cwd (fail-open; an archive error never loses a paid turn).

## [0.3.0] — 2026-12-11

### Added
- Clarify auto-answer: `clarify_answer` profile + `tool_execution` middleware
  (tier ladder deepseek-v4-pro → gemini-4-neon → claude-opus-5.5; only technical questions
  are auto-answered; loop guard; audit log).
- Session budget ($2 default, all paid calls) and dynamic output-token budget
  (`max_tokens = max(effort floor, 4 × target_tokens)`).
- Project review fixes P1–P5 (argument validation, model default alignment, dead
  wrapper removal, `cost.source`, invalid-JSON logging).

## [0.1.0] — 2026-10-08

### Added
- First working plugin: `consult` / `refine`, 5 profiles, Segmind + DeepSeek providers,
  cost tracking, fail-closed JSON schema validation, offline unit tests.
