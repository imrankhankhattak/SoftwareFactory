# Deviations from SoftwareToMake.md (spec §22: documented and approved before building)

The factory builds a Python-only, headless **core-loop slice** first: `workflow_core_a` (record, observe, compile) and `workflow_core_b` (review, approve, execute, log). Everything below is deferred to a later factory run. It is not dropped.

| Spec requirement | In this slice | Planned run |
|---|---|---|
| Electron desktop app (§4, §13) | None. Recording uses Playwright on a Chromium page | `desktop_shell` |
| Chrome MV3 extension recorder | An injected page script (`add_init_script`) does the same capture | `recorder_extension` |
| React + Tailwind UI, Validation Studio panels (§8.2, §14) | Studio actions are a Python API and REST endpoints only | `studio_ui` |
| AI compiler using an LLM (§7) | Deterministic rule-based compiler with an `llm_hook`. Valid LLM output is still schema-checked | `compiler_llm` |
| OCR, vision, coordinate-first targeting (§6.2) | DOM and accessibility only. Coordinates are stored as a fallback | Phase 2 |
| PostgreSQL, S3, Redis + Celery (§13) | SQLite and the local filesystem, single process | `platform_infra` |
| OAuth/OIDC, RBAC, multi-tenant orgs (§3, §12.3) | Users are plain strings, with no auth | `platform_infra` |
| Encryption at rest (§5.6, §12.3) | Not encrypted. Sensitive values are masked or hashed, never stored as plaintext (AC-13) | `platform_infra` |
| Supervised mode UI controls (§9.3) | Unattended mode, plus a cancel flag in the API | `studio_ui` |
| 99.5 / 95 / 90 % benchmark targets (§17.1) | Measured on one fixture app only, not an agreed benchmark | after `studio_ui` |

Approved by: ____________ Imran khan Date: 11-December-2026
