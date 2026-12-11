# Deviations from SoftwareToMake.md for studio_a (spec §22)

Builds on `workflow_core_a`/`workflow_core_b`, whose deviations still apply. This slice covers part of `studio_ui`.

| Spec requirement | In this slice | Planned run |
|---|---|---|
| React + Tailwind Validation Studio (§8.2, §14) | One static HTML page with plain JS. It covers record, review (name/value/target JSON edit, delete), approve, publish, run and history | `studio_b` (React, step reorder, screenshots per step, side-by-side recording view) |
| Recording via extension or desktop app (§4) | The API launches a visible Chromium; the user works in that window | `recorder_extension` / `desktop_shell` |
| Supervised mode (§9.3) | Not yet: runs are unattended, and the result is shown when the run ends | `studio_b` |
| Users and roles (§3) | Every studio action is done as user `studio` | `platform_infra` |

Approved by: Imran khan Date: 11-December-2026
