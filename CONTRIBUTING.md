# Contributing to StoryLoom

Thank you for helping improve a local-first, privacy-conscious writing tool. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Development environment

- Python 3.10+ (CI checks 3.10 and 3.12)
- Git and optionally [uv](https://docs.astral.sh/uv/)
- No Node installation or front-end build step

```bash
git clone https://github.com/Lan-xi-2027/storyloom.git
cd storyloom
uv sync --extra dev
uv run storyloom demo
```

Without uv: create `.venv`, activate it, run `python -m pip install -e '.[dev]'`, then `storyloom demo`.

## Before submitting

```bash
uv run ruff check src tests
uv run ruff format --check src tests
uv run pytest
uv run python -m build
```

The project requires Ruff, formatting, all tests, package builds, and at least 70% total Python coverage. Use local mocks for providers; never use a real paid API in tests. A pre-existing Starlette/TestClient deprecation warning is not a product failure, but dependency upgrades should resolve it deliberately.

Use [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`. Keep each change reviewable and leave the app runnable after every commit.

## Add a generic style preset

1. Copy `examples/sample_style.yaml` to `presets/styles/your-style-id.yaml`.
2. Use an ID matching `^[a-z0-9][a-z0-9-]{0,63}$` and fill all required fields: `id`, `name`, `name_en`, `description`, `style`, `positive`, `negative`, `notes`.
3. Copy the same file to `src/storyloom/resources/styles/` so installed wheels include it.
4. Add tests if behavior changes. Document the style only if it adds a distinct user-facing capability.
5. Use generic fictional material only. Do not submit personal characters/OC, private writing, personal style collections, local paths, or identifying metadata.

## Add an LLM or image provider

1. Subclass the relevant base interface in `providers/base.py`.
2. Implement health, generation, and (for LLMs) streaming and JSON behavior without leaking upstream bodies, headers, or keys.
3. Register it in the corresponding `registry.py` and add validated configuration fields.
4. Preserve cancellation, timeouts, readable error kinds, and safe metadata. Do not make background requests at import or startup.
5. Add complete MockTransport tests, including auth/not-found/rate-limit/timeout/connection failures and payload semantics.
6. Update both READMEs and `config.example.toml`. Never claim compatibility that tests or documentation do not support.

## Front-end changes

Use native ES modules and the existing i18n catalog. Add both `en-US` and `zh-CN` keys. Keep interface language separate from prompt translation. Use safe text handling and escaped Markdown; do not inject raw user HTML. No CDN, hosted fonts, framework runtime, npm build, telemetry, or automatic update requests. Check narrow-screen layouts and keyboard focus.

## Privacy checklist

- No real names, personal drive paths, personal articles, private characters, private proxy addresses/ports, or real credentials in fixtures or examples.
- No `data/`, database files, `.env`, real `config.toml`, generated user images, logs, or coverage output committed.
- API keys are environment values, never source constants or browser-readable settings.
- Demo data remains generic, fictional, and offline.

## Pull request checklist

- [ ] The change is scoped and explained, including user-visible effects.
- [ ] Tests and docs were updated where appropriate.
- [ ] Ruff, formatting, pytest/coverage, and build pass locally.
- [ ] No secrets, personal data, generated user data, or external front-end resources were added.
- [ ] Both language catalogs remain aligned; UI changes were checked in both languages where practical.
- [ ] Migrations/backups preserve existing user data and have recovery coverage.
- [ ] `CHANGELOG.md` was updated for notable unreleased changes.
