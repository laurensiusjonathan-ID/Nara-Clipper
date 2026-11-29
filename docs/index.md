# Nara Clipper - Documentation Index

> Master navigation · Last updated: 2026-11

## Current Documentation

### Getting oriented

- [`project-overview.md`](project-overview.md) — what this project is, proven results, tech at a glance
- [`architecture.md`](architecture.md) — system architecture for both modes (start here)
- [`../README.md`](../README.md) — repo front page, quick starts for both modes

### Flagship: VPS pipeline (`vps/`)

- [`../vps/README.md`](../vps/README.md) — pipeline overview + deploy quick start
- [`../vps/DEPLOYMENT.md`](../vps/DEPLOYMENT.md) — full deployment guide (cookies, OAuth, agent, ops, security)
- [`../vps/TESTING.md`](../vps/TESTING.md) — unit/integration/E2E testing + live-run evidence

### GPU mode (root)

- [`QUICKSTART.md`](QUICKSTART.md) — 5-minute local setup
- [`SETUP_GUIDE.md`](SETUP_GUIDE.md) — complete installation and troubleshooting
- [`../uploader/README.md`](../uploader/README.md) — YouTube draft-upload client used by the web UI

### Engineering story (portfolio)

- [`case-study-clip-pipeline.md`](case-study-clip-pipeline.md) — commit-evidenced reliability case study
- [`change-log-evidence.md`](change-log-evidence.md) — commit-to-claim mapping
- [`CHANGELOG.md`](CHANGELOG.md) — version history

### Process and safety

- [`SECURITY.md`](SECURITY.md) — vulnerability reporting and secret handling
- [`CONTRIBUTING.md`](CONTRIBUTING.md)
- [`public-readiness-checklist.md`](public-readiness-checklist.md) / [`PUBLIC_RELEASE_CHECKLIST.md`](PUBLIC_RELEASE_CHECKLIST.md)
- [`FINAL_TEST_CHECKLIST.md`](FINAL_TEST_CHECKLIST.md)

### Design history

- [`plans/`](plans/) — dated feature design documents
- [`superpowers/`](superpowers/) — VPS pipeline design + plan (`superpowers/specs/2026-10-02-vps-pipeline-design.md`)

## Archive

- [`archive/`](archive/README.md) — January 2026 era documentation (pre-refactor
  `services/` layout, pre-VPS-pipeline). Historical only.

## Reading Order for New Developers

1. [`project-overview.md`](project-overview.md)
2. [`architecture.md`](architecture.md)
3. Deploy path: [`../vps/README.md`](../vps/README.md) or GPU path: [`QUICKSTART.md`](QUICKSTART.md)
4. [`case-study-clip-pipeline.md`](case-study-clip-pipeline.md) for the engineering story
