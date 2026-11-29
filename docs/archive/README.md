# Archive — January 2026 Era Documentation

These documents were generated on 2026-01-11 during the original
"document project" phase. They describe the system **as it was then**: a
single GPU-mode monolith with a `services/` layout, before the pipeline was
refactored (`ef78957`), before the torch-free `vps/` pipeline existed, and
before the automation agent was replaced by `vps/agent/` + `uploader/`.

They are kept for provenance — they document the reasoning and API shapes at
the time — but they are **historical**. Where they conflict with
[`../architecture.md`](../architecture.md) or [`../project-overview.md`](../project-overview.md),
the current docs win.

| File | What it covered |
|------|-----------------|
| `ai-ml-service-architecture.md` | Deep dive into the original AI/ML service layer |
| `api-contracts-main.md` | REST API contracts (14 endpoints, pre-refactor shapes) |
| `data-models-schemas.md` | Core data models and file lifecycle |
| `component-inventory.md` | Component catalog and reusability matrix |
| `source-tree-annotated.md` | Annotated file tree (`services/` era) |
| `development-deployment-guide.md` | Dev/deploy guide for the original monolith |
| `data-flow-architecture.md` | Data flow diagrams |
| `technical-reality-accuracy-filesize.md` | Technical constraints and file-size accuracy notes |
| `clipper-prd.md` | Original product requirements document |
| `prd-update-reframing-speakers.md` | PRD update for speaker reframing |
