# Change Log Evidence Map

This document maps notable repository changes to engineering signals relevant for pipeline/harness work.

## Reliability and Pipeline Robustness

| Commit | Change | Engineering Signal |
|---|---|---|
| `3121eac` | Video input validation + job management | Early-stage validation and controlled pipeline entry |
| `200d077` | Complete clipping pipeline implementation | End-to-end orchestration foundation |
| `34834a7` | Batch processing + GPU-aware scheduling | Throughput and resource-aware execution control |
| `60e520f` | Stream normalization before xfade | Defensive media composition for format/timebase mismatch |
| `44e2481` | Download client adjustment for HD retrieval | Practical ingestion resilience |

## Quality Control Iteration

| Commit | Change | Engineering Signal |
|---|---|---|
| `0340204` | FFmpeg expression-based reframing + diarization config | Reframing quality tuning through deterministic expressions |
| `691b98c` | Face-position centering for close-up scenes | Visual consistency and target tracking stabilization |
| `13c4ff6` | Reprocess menu + speaker-aware cropping | Fast correction loop without full restart |
| `c0499aa` | Lip-sync validation + speaker-side mapping improvements | Better speaker alignment and quality guardrails |
| `43e4b4a` | Source channel overlay + scene detection caching | Output context fidelity + repeat-work reduction |

## Architecture and Maintainability

| Commit | Change | Engineering Signal |
|---|---|---|
| `4728697` | Split monorepo into core/full/lite modules | Clearer system boundaries and deployment flexibility |
| `b7c3ba3` | History browser + unified output storage + startup script | Traceability and operational UX improvements |
| `64153d2` | Provider-specific request format support | Interface adaptation for multi-provider reliability |
| `d6ef6e1` | Z.AI provider integration with Anthropic-like format support | Controlled provider expansion with compatibility handling |

## Security and Public-Readiness

| Commit | Change | Engineering Signal |
|---|---|---|
| `33f6dd3` | Remove hardcoded API keys + update `.env.example` | Secret hygiene baseline |
| `530d891` | README/docs cleanup for wider consumption | Public onboarding quality |
| `0aaf4e3` | Same-origin API guards + safer error responses | Request boundary and error-surface hardening |
| `e36bc1d` | Harden public-readiness checks + README refresh | Repository release discipline |
| `c2c0080` | Replace token examples with safe placeholders | Documentation-level secret leak prevention |

## Notes

- This map is intentionally evidence-first and avoids claiming complete maturity across every automation path.
- It is best read alongside:
  - `docs/case-study-clip-pipeline.md`
  - `docs/public-readiness-checklist.md`
