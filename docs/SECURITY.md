# Security Policy

## Reporting a Vulnerability

If you find a security issue, do not open a public issue with exploit details.

- Send a private report to the project maintainer.
- Include clear reproduction steps and expected impact.
- If possible, include affected files and a minimal proof of concept.

## Scope

Security reports should focus on:

- Secrets exposure risks
- Unsafe command execution
- Path traversal and file overwrite risks
- Authentication or authorization flaws
- Dependency vulnerabilities with practical impact

## Response Expectations

- Initial acknowledgement: best effort within 72 hours
- Triage and severity assessment: best effort within 7 days
- Fix timeline: depends on impact and complexity

## Secret Handling

- Never commit API keys, tokens, or credentials.
- Use `.env` for local secrets and `.env.example` for placeholders only.
- Runtime artifacts (logs, tokens, generated outputs) should remain untracked.
