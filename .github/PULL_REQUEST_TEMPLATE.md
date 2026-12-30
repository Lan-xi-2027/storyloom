## Summary

<!-- What changed and why? Link the relevant issue. -->

## Verification

<!-- List exact commands/results and any manual checks. Do not claim real-service compatibility from mocks alone. -->

- [ ] `ruff check src tests`
- [ ] `ruff format --check src tests`
- [ ] `pytest` (including 70% coverage gate)
- [ ] `python -m build`
- [ ] The app starts after this change.

## Privacy and compatibility

- [ ] No credentials, real names, personal paths, private writing, private characters/styles, or user-generated data were added.
- [ ] No `data/`, database, `.env`, real `config.toml`, generated images, logs, or build artifacts are committed.
- [ ] No CDN, online font, telemetry, or Node build dependency was introduced.
- [ ] English and Chinese catalogs/docs were updated where needed.
- [ ] Existing data and migrations remain safe; backup/rollback behavior is covered where relevant.

## Notes for reviewers

<!-- Provider limitations, screenshots with fictional content, migration details, or follow-up work. -->
