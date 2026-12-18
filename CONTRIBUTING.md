# Contributing

Issues and pull requests are welcome.

This repository is a **snapshot** of an upstream development repository: `main` always
holds a single snapshot commit, so git history is not continuous here. Incoming pull
requests are reviewed and, if accepted, re-applied upstream and published in the next
snapshot.

## Before you open a PR

1. Run the offline test suite — it must stay green (no network in tests):

   ```bash
   python -m pip install requests   # only runtime dependency
   python -m unittest discover -s tests -t .
   ```

2. Keep changes small and focused; use [Conventional Commits](https://www.conventionalcommits.org/)
   prefixes (`feat:`, `fix:`, `docs:`, `test:`).

3. Data changes are catalog/profile edits, not code:
   - new provider or model → `catalog/models.json` (URL, `auth.env` name, `effort` set,
     `pricing` — keep $/1M in/out and cite where the price came from in the PR text)
   - new task profile → `profiles/profiles.json` (system prompt, output schema, defaults)
   - `alias` in the catalog is a short label for prompts; the plugin does not resolve
     aliases — the `model` parameter takes the full id.

4. **Never** put API keys, `.env` content, private hostnames, tailnet/LAN IPs or personal
   paths into code, tests, issues or PRs. Use placeholders (`.env.example`, `test-key`).

5. If behaviour or the model table changes, update `README.md` and `CHANGELOG.md`
   (Keep a Changelog format).

## License

By contributing you agree that your contribution is licensed under the MIT License
(see [LICENSE](LICENSE)).
