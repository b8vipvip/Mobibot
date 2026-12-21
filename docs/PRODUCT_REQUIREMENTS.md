# Mobibot Product Requirements

Status: baseline requirements for engineering decomposition.
Product: Mobibot. Initial OS: Android. Run modes: PC-assisted and on-device. AI: full. Development scope: full.

## 1. Vision and outcomes
Mobibot lets users describe, build, inspect, debug, execute and maintain Android automation workflows in Python. It combines a Windows desktop studio, shared Python SDK, Android standalone runtime, visual recognition, AI assistance and optional cloud orchestration.

Both run modes are first-class. PC mode uses authorized ADB connections. On-device mode uses a Kotlin Android host and Python runtime. The SDK API should remain consistent; unavailable or permission-gated features return structured capability states.

## 2. Personas
- Python beginner needing guided examples and AI assistance.
- Automation developer needing SDK, editor, debugger and reusable modules.
- QA engineer needing deterministic flows, screenshots, logs and device matrices.
- Power user needing standalone scripts and schedules.
- Team administrator needing enrollment, access control, audit and policy.

## 3. Core user journeys and outcomes
### Connect and inspect
Install desktop tools, connect an authorized phone, inspect model/OS/resolution/density/capabilities, view live screen and inspect coordinates/colors/UI tree. Must distinguish connected, offline and unauthorized states; preview coordinates must map to device pixels.

### Create and execute Python
Create a project, write code with completion/docs, run on a selected device, view correlated logs/screenshots/errors, stop and export. Runs have unique IDs; stop is reliable; stack traces are retained; dependencies are declared.

### Visual automation
Capture screen, select region, create image/color template, tune thresholds and preview matches. Results expose confidence and bounding boxes; no-match differs from engine failure.

### AI-assisted authoring
Describe task; AI clarifies missing details, creates typed plan and code, lists required capabilities, validates code and generates tests. User reviews code diff and approves execution. AI may diagnose results and propose repairs, but cannot silently overwrite or execute generated scripts.

### Standalone Android
Install signed runtime, import project, review capability requests, grant Android permissions through system UI, run/pause/resume/stop, inspect logs and export diagnostics. Permission denial and OS background limits are explicit.

### Multi-device/cloud
Enroll devices with scoped credentials, assign projects/runtime versions, dispatch approved tasks, track status/artifacts/audit, revoke devices. Task delivery is idempotent and device identity unique.

## 4. Functional requirements
### Device management
- ADB discovery and explicit states: device, offline, unauthorized, missing permissions, unknown.
- USB and supported Wi-Fi ADB; multiple devices; reconnect events.
- Device metadata: model, manufacturer, Android/API level, resolution, density, orientation and available safe metadata.
- Diagnostics export and stable device selection.

### Automation actions
- Tap, long press, double tap, swipe, drag, multi-touch where supported.
- Back/home/recents, key input and text input subject to Android constraints.
- Wait, polling, timeout, retry and cancellation.
- App launch and permitted package/app inspection.
- File, clipboard, notification and media APIs only through explicit capabilities.
- Physical and normalized coordinates, rotation-aware transforms and safe-area handling.

### Screen and visual inspection
- Screenshot and optional video stream; crop, resize, rotate, annotate and compare.
- Template matching with score, bounding box, ROI and optional multi-scale search.
- Color sampling/search with tolerance and color-space selection.
- OCR with language, bounding boxes and confidence.
- Optional object detection with model/version metadata.
- Magnifier, coordinate picker, pixel/color panel, UI hierarchy where user-enabled and exposed by target app.

### Python SDK
- Stable typed API, structured results/errors, versioned capability contract.
- Same names and semantics across PC and Android where supported.
- Sync and async APIs, timeouts, cancellation and event subscriptions.
- Project manifest, dependencies, examples and compatibility policy.

### Windows desktop studio
- Installer/updater with rollback; project explorer and Python editor.
- Syntax highlighting, completion and diagnostics.
- Device manager, live screen, inspector, command palette and asset manager.
- Run/stop/pause/resume, structured console and log export.
- Breakpoints, step execution, stack and variable inspection.
- Project import/export and templates.

### Android runtime
- Signed APK, onboarding, project import and local execution.
- Embedded Python after feasibility and licensing review.
- Versioned Kotlin/Python bridge and capability manifest.
- Permission setup, foreground execution/notification where required, user-visible controls.
- Logs, crash diagnostics, project storage and safe update/rollback.

### AI
- Provider abstraction for cloud and local models.
- Natural-language task decomposition and clarification.
- SDK-aware Python generation and API grounding.
- Screenshot/UI-tree interpretation only from authorized data.
- Explanation, static review, test generation, failure diagnosis and diff-based repair.
- Project-scoped context controls, usage/cost/latency reporting.
- Policy engine and explicit approval before execution.

### Cloud (later)
Identity/workspaces, device enrollment/revocation, project/script versions, task dispatch/queue/retry/cancel, device health, audit, role-based access, secrets and web console.

## 5. Non-functional requirements
Reliability: no silent success; typed actionable errors. Performance: responsive actions and non-blocking desktop preview. Compatibility: explicit Android device/API matrix. Maintainability: modular packages, typing, API versioning and tests. Accessibility: keyboard-operable desktop UI. Privacy: user-controlled screenshot/log/AI context. Security: least privilege, scoped tokens, signed updates and audit. Localization-ready for English and Simplified Chinese.

## 6. Boundaries and non-goals
No root requirement for baseline features. No guarantee of indefinite background execution. No bypass of Android permissions, authentication, CAPTCHA, payment confirmation or app security boundaries. No covert surveillance, credential theft or unauthorized account access. A subprocess is not a security sandbox. Platform-specific unsupported capabilities must be clearly reported.

## 7. Release definition
A release requires compatible SDK/desktop/runtime versions, green CI, supported-device smoke tests, documented permissions and limitations, verified install/upgrade/rollback, signed artifacts and release notes.
