# Security Policy

## Supported versions

StoryLoom v0.1.x is the initial release line. Security fixes are applied to the latest available release; older development snapshots are not supported.

## Reporting a vulnerability

Please do not open a public issue for an exploitable vulnerability. Use the repository owner's GitHub **private vulnerability reporting** feature when available. If it is unavailable, contact the maintainer through the non-public contact listed on their GitHub profile. Do not post a real API key, private article, personal file path, or user database in a report.

Include:

- Affected version/commit and operating system
- Reproduction using generic fictional data
- Impact and attack preconditions
- Suggested mitigation, if known

The maintainer will acknowledge receipt when practical, investigate, coordinate a fix, and disclose after users have a reasonable upgrade path. Timelines depend on severity and maintainer availability; no guaranteed response SLA is implied.

## Local-only trust model

StoryLoom is single-user software without authentication. It defaults to `127.0.0.1`; keep it there unless you understand and control the exposure. Binding to `0.0.0.0`, a LAN address, or a public interface can allow others to read or change articles, invoke paid APIs, generate images, and restore backups. Startup and settings display a warning, but a warning is not access control.

Do not expose the raw app directly to the Internet. If remote access is essential, use a trusted firewall and an authenticated TLS reverse proxy, and understand that this setup is outside the default threat model.

## Provider and secret safety

- Text is sent only when the user explicitly requests a configured provider operation. Review the provider's own privacy policy.
- Store keys in environment variables or local `.env` for browser/CLI use. In the Windows desktop app, keys entered in Settings are encrypted with Windows DPAPI for the current user in `%LOCALAPPDATA%\StoryLoom\credentials.json` (never `config.toml`, Git, screenshots, logs, issue reports, generated examples, or backups).
- Provider errors intentionally exclude response bodies and headers. Do not weaken this behavior in debugging patches submitted upstream.
- Backups contain user writing and generated images. Configuration is sanitized, but the archive itself is sensitive; store and share it accordingly.

## Application protections

The app escapes raw Markdown HTML, validates file/archive paths, limits imports and archive expansion, sanitizes backup configuration, uses SQLite parameterized queries, and disables public API documentation endpoints. These controls do not replace safe network exposure or operating-system permissions.

Dependency vulnerabilities should also be reported privately when they create a concrete StoryLoom exploit path. Automated scanner output alone may be filed publicly only when it contains no private environment information or working exploit.
