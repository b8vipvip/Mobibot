# Mobibot Development Roadmap

## Delivery rules
Build testable vertical slices. Android is the first OS; both PC-assisted and on-device modes are in scope. AI is full-scope but depends on stable SDK/runtime contracts. No calendar dates are fabricated; milestone order and exit criteria are the baseline.

## Workstreams
- WS1 SDK/protocol: API, models, capability manifest, bridge schemas.
- WS2 PC adapter: ADB lifecycle, actions, screenshots, transport.
- WS3 Desktop: Windows UI, editor, inspector, debugger.
- WS4 Android: Kotlin host, Python runtime, native capabilities.
- WS5 Vision: image/color/OCR/object detection.
- WS6 AI: planning, generation, review, execution feedback and repair.
- WS7 Cloud: identity, devices, projects, scheduling and audit.
- WS8 Quality/release: CI, device lab, packaging, signing, update/rollback.

## M0 — Repository and engineering foundation
Tasks: monorepo conventions, license, security and contribution docs; toolchain/dependency policy; GitHub Actions for lint/type/unit/Android build; issue/PR templates; SDK versioning and error/capability taxonomy.
Exit: clean checkout builds; PR CI works; documented commands reproduce checks.

## M1 — SDK contract and PC device control (P0)
Tasks: device discovery/selection/lifecycle; tap/long-press/swipe/drag/key/text; screenshot metadata/orientation/coordinate transforms; app launch/inspection; timeout/cancellation/retry/typed errors; ADB USB/Wi-Fi harness.
Exit: fake and ADB contract tests pass; at least two physical Android devices pass core actions; reconnect and unauthorized states tested.

## M2 — Desktop Studio shell (P0)
Tasks: PySide6 shell/project manager; device/status panel; live view and coordinate transform; Python editor/project tree/API completion; run/stop and structured console; project manifest/dependencies.
Exit: installer works on clean Windows VM; preview does not freeze UI; script run/stop/log export reliable.

## M3 — Visual inspector and vision core (P0/P1)
Tasks: capture/crop/annotate/assets; magnifier/color/coordinate picker; template matching with threshold/ROI/multi-scale; color search; OCR adapter; screenshot regression corpus.
Exit: precision/recall measured on labeled corpus; coordinate mapping verified across densities/orientations; CPU/memory budgets documented.

## M4 — Runner and debugger (P1)
Tasks: run event protocol and IDs; pause/resume/stop/cancel; breakpoints/step/stack/variables; failure artifacts and replay where feasible; project dependency lock.
Exit: no orphan process after stop/timeout; debugger consistent through exceptions/device loss; run artifact records script/runtime versions.

## M5 — Android runtime feasibility and MVP (P0 feasibility, then P1)
Tasks: CPython packaging/license comparison; Kotlin runtime shell and bridge prototype; permission/capability onboarding; screenshot and supported input adapters; project import/local execution; foreground service/notification; crash recovery.
Exit: signed debug APK on target matrix; permission denial/process death handled; shared contract tests pass for supported capabilities; ABI/package/app-size report delivered.

## M6 — AI automation agent (P1)
Tasks: provider abstraction; typed task planner/clarification; SDK-grounded code generation; AST/dependency/policy validation; screenshot/UI context; human approval; failure analysis/diff repair; tests/evidence report.
Exit: benchmark tasks have measured success/edit/regression rates; no script runs before approval; unsafe prompts blocked; tool calls auditable.

## M7 — Cloud and multi-device (P2)
Tasks: identity/workspaces/RBAC; unique device enrollment/revocation; project/script registry; task queue/dispatch/idempotency/cancel; logs/artifacts/audit; admin console.
Exit: concurrent jobs isolated; revoked devices cannot dispatch/retrieve artifacts; retry cannot duplicate non-idempotent actions without policy approval.

## M8 — Commercial release hardening
Tasks: signed Windows installer and updates; Android release signing/staged rollout; opt-in diagnostics; third-party notices/SBOM; performance/security/device matrix; user docs/examples/migration.
Exit: clean install/upgrade/rollback/uninstall; signed artifacts verified; no release-blocking security/data-loss defects; known limitations published.

## Priority and dependency summary
| Priority | Deliverable | Dependency |
|---|---|---|
| P0 | SDK contract, ADB, CI, typed errors | M0 |
| P0 | Desktop device panel and live screen | M1 |
| P0 | Basic inspector and runner | M1-M2 |
| P0 | Android Python packaging spike | M0-M1 |
| P1 | OCR and robust matching | M3 |
| P1 | Debugger and project packaging | M2 |
| P1 | Kotlin runtime MVP | M5 |
| P1 | AI planning and safe codegen | stable SDK docs |
| P2 | YOLO and advanced vision | M3 |
| P2 | Cloud orchestration | M1/M5 |
| P2 | Marketplace/team/billing | M7 |

## First ten engineering tickets
1. Define SDK capability/error/result schemas.
2. Implement ADB discovery and lifecycle.
3. Implement touch/swipe/key/text adapters.
4. Implement screenshot metadata and coordinate transforms.
5. Create fake backend and shared contract tests.
6. Create PySide6 app shell.
7. Add live screen and coordinate inspector.
8. Add Python project manifest, runner and structured logs.
9. Complete CPython-on-Android packaging/ABI/license feasibility report.
10. Prototype Kotlin bridge and parity test for screenshot/action.

## Branch and PR policy
Every independent change branches from latest main and has its own focused PR. PR includes code, tests, device evidence, docs, known limitations and security impact. Required CI passes before merge. Mock tests alone cannot close device/runtime acceptance. Roadmap status changes with evidence in the same PR.
