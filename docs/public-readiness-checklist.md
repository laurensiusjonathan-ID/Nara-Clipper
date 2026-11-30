# Public Readiness Checklist

This checklist captures practical gates used to prepare the repository for public visibility.

## 1) Secrets and Credential Hygiene

- [x] `.env` is ignored and not tracked.
- [x] `.env.example` exists for safe onboarding.
- [x] Token/examples in docs use placeholders, not real credentials.
- [ ] Run a full-history secret scan before final public promotion (recommended: `gitleaks`).
- [ ] If any leaked credential is found in history: rotate and rewrite history as needed.

## 2) Runtime Artifact Hygiene

- [x] Runtime and temporary artifacts are ignored (`temp/`, `output/`, `logs/`, downloads, etc.).
- [x] Automation token/log/data paths are ignored.
- [ ] Confirm no generated media/debug artifacts are currently staged.

## 3) Internal/Private Material Exposure

- [x] Internal planning/tooling folders are ignored via `.gitignore`.
- [x] User-local config (`user_config.json`) is ignored.
- [ ] Re-check for any newly added internal notes before release tagging.

## 4) Documentation Readiness

- [x] Root `README.md` exists and supports fast onboarding.
- [x] Security policy present (`docs/SECURITY.md`).
- [x] Setup/quickstart paths are documented.
- [ ] Ensure all examples use safe defaults and do not imply embedded secrets.

## 5) Repository State and Release Discipline

- [ ] Ensure local `main` is fully synchronized with remote before announcement.
- [ ] Use a dedicated release commit message for public-ready snapshot.
- [ ] Create a release tag once checks pass.

## 6) Known Scope Statement (For Public Clarity)

Use explicit scope language in docs:

- Core clip pipeline workflows are stable for primary use cases.
- The VPS pipeline's clip stages (download → transcript → LLM selection → reframe → caption) are proven on a real source; the opt-in auto-upload agent is still maturing in live operation.
- The project emphasizes iterative reliability and quality hardening over premature claims of full orchestration maturity.

## 7) Final Publish Gate

Before publicly promoting the repository, pass all checks below:

- [ ] Secret scan completed (working tree + history)
- [ ] No sensitive files tracked
- [ ] README and setup docs validated on a clean environment
- [ ] Main branch synchronized with remote
- [ ] Public-ready commit + tag created

If any item fails, hold release promotion until corrected.
