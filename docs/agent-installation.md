# Agent-assisted installation contract — pre-binary-release

There is no installable RecallFrame release yet. An agent must stop and report that fact. It must not build or install the current source tree for a non-technical user.

The `0.1.0a1` source-preview candidate is for developer review only. Its
presence in a public source repository, if later approved, would not turn a
GitHub source archive into an installation artifact.

When an audited release exists, this document will require the agent to:

1. Ask or detect the operating system and CPU architecture.
2. Stop if the platform is not explicitly supported. The first target is Windows 10/11 x64 only.
3. Read the machine-readable release manifest and choose the latest stable artifact.
4. Download a release artifact, not the repository source archive.
5. Verify the exact SHA-256 before opening or extracting it.
6. Use no administrator privileges unless a future documented feature genuinely requires them and the user separately approves.
7. Never disable antivirus, SmartScreen, or other operating-system protections.
8. Never modify system Python or scan unrelated user directories.
9. Keep application data in the documented RecallFrame namespace.
10. Use only the bundled synthetic sample for the installation smoke test.
11. Report the application path, data path, model path, version, verification result, and uninstall procedure.
12. Stop on checksum, signature, platform, permission, or privacy mismatches.

## Planned copy-ready user prompt

```text
Install the latest stable RecallFrame release by following docs/agent-installation.md exactly. Use a verified release artifact, not a source build. Do not use administrator privileges, modify system Python, read private course files, disable security protections, or upload user data. Verify SHA-256, run only the public sample smoke test, and report the app, data, model, and uninstall locations.
```
