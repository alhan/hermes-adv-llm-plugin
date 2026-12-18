# Security Policy

## Supported versions

| Version | Supported |
|---------|-----------|
| 0.5.x   | Yes       |
| < 0.5   | No        |

## Reporting a vulnerability

**Please do not open public issues for security problems.**

Use GitHub's private vulnerability reporting:
<https://github.com/alhan/hermes-adv-llm-plugin/security/advisories/new>

Useful in a report: affected version (`plugin.yaml`), component/file, reproduction
steps, and possible impact. Remove real API keys from any logs before sending.

Initial response target: 7 days. Fix timing depends on severity.

## Scope

This repository's source code (`tools.py`, `clarify_middleware.py`, `core/`,
`providers/`, `schemas.py`). Vulnerabilities in third-party dependencies
(Hermes Agent, `requests`) should be reported to the upstream project.

## How this plugin handles secrets

- API keys are read from the Hermes secret store (`~/.hermes/.env`, mode 600) through
  `agent.secret_scope.get_secret`, using the env var name in the catalog provider's
  `auth.env`. They are never written to the repository, the pack state or logs.
- A missing key fails closed (`eksik API anahtarı: <VAR>`); the request is not sent.
- Never commit a `.env` file or a catalog with an inline key — the catalog only
  references env var names.
