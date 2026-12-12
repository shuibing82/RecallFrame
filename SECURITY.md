# Security policy — source-preview candidate

`0.1.0a1` is an experimental source preview. Use Security → Report a vulnerability when available. If unavailable, withhold sensitive details.

Do not publish suspected vulnerabilities, private recordings, local paths, or
exported learning packages in a public issue. When a GitHub repository exists,
its owner must enable GitHub private vulnerability reporting before public
publication. Until that route is configured, the publication gate remains
incomplete.

## Security boundaries for development

- Bind no unauthenticated local service port in the desktop MVP.
- Do not require administrator privileges by default.
- Do not disable antivirus, SmartScreen, Gatekeeper, or operating-system protections.
- Verify downloaded engines, models, and release artifacts with SHA-256 and an approved source.
- Keep secrets out of source, configuration examples, logs, tests, and Git history.
- Treat imported archives and legacy data as untrusted input.

## Supported versions

No version currently receives security updates under a published support
commitment. This section must be replaced with an explicit supported-version
table before the first stable or binary release.
