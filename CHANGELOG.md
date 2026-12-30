# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-31

### Added

- Local article library with search, Markdown/TXT import, optional DOCX import, chapters, and safe reading previews.
- OpenAI-compatible and Anthropic LLM providers with streaming continuation/rewriting, cancellation, JSON generation, connectivity checks, and readable sanitized errors.
- Prompt workshop with generic style presets, custom YAML/JSON styles, multi-scene generation, one repair retry, editable English/Chinese prompt fields, deduplication, weighted-tag preservation, length warnings, and JSON/CSV/TXT export.
- ComfyUI and A1111-compatible image backends, queued generation, retries, local image gallery, and reproducibility metadata.
- SQLite schema migrations with automatic backups and portable, staged ZIP backup/restore with path-traversal and archive-bomb defenses.
- Bilingual responsive native web interface, first-run wizard, settings, demo mode, CLI doctor, and start scripts.
- Offline demo with fictional content and fake local providers; no API key or external request required.
- Cross-platform CI, provider/configuration/security tests, 70% coverage gate, contribution/security/conduct documentation, and MIT licensing.

### Security

- Loopback-only default binding and visible non-loopback warnings.
- API keys are environment-only and excluded from settings, logs, examples, and backup configuration.
- Escaped Markdown raw HTML, safe image paths, restricted archive members, and upload/expansion limits.
- No telemetry, account system, hosted front-end resources, or automatic update requests.

[Unreleased]: https://github.com/Lan-xi-2027/storyloom/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Lan-xi-2027/storyloom/releases/tag/v0.1.0
