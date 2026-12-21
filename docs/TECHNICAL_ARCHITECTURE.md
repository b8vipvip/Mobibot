# Mobibot Technical Architecture

## 1. Overview
A shared Python SDK fronts multiple adapters. Windows desktop uses ADB for PC-assisted execution. Android runtime uses a Kotlin host and permission-aware native bridge. Vision/OCR services consume authorized screenshots and UI metadata. AI plans and generates scripts outside the trusted execution core. An optional cloud plane manages users, devices, projects and tasks.

    AI planner/codegen/review/repair
                |
       policy + human approval
                |
       project/task protocol
          /             \
 Windows Studio       Android Runtime
 PySide6 + SDK        Kotlin + Python
      |                    |
 ADB transport        native bridge
      |                    |
      +---- Android device-+
                |
       screenshot/UI/app state
                |
       vision and OCR adapters

## 2. Monorepo structure
    Mobibot/
    ├── apps/
    │   ├── desktop/             # PySide6 Windows Studio
    │   ├── android/             # Kotlin Android Runtime
    │   └── web-console/         # optional cloud console
    ├── packages/
    │   ├── mobibot-sdk/         # public Python API and models
    │   ├── mobibot-protocol/    # bridge/event schemas
    │   ├── mobibot-adapter-adb/ # PC ADB adapter
    │   ├── mobibot-adapter-android/ # Android bridge client
    │   ├── mobibot-vision/      # OpenCV matching/color
    │   ├── mobibot-ocr/         # OCR abstractions
    │   ├── mobibot-runner/      # execution lifecycle
    │   ├── mobibot-debugger/    # breakpoints/inspection
    │   ├── mobibot-ai/          # planning/codegen/review/repair
    │   └── mobibot-project/     # manifest/dependencies
    ├── android/
    │   ├── app/ bridge/ accessibility/ projection/
    │   ├── foreground/ python-runtime/
    ├── server/
    │   ├── api/ worker/ scheduler/ migrations/
    ├── tests/
    │   ├── unit/ contract/ integration/ android-instrumented/
    │   ├── device-matrix/ performance/ security/
    ├── examples/ templates/ docs/ scripts/
    └── .github/workflows/

## 3. Design principles
1. One public SDK contract, multiple platform adapters.
2. Capability-aware behavior; report supported, unavailable and permission-required states.
3. Kotlin owns Android permissions and lifecycle.
4. AI output is untrusted until validated and approved.
5. Every run/step has correlation IDs and structured results.
6. Core local execution does not require cloud connectivity.
7. SDK, runtime, bridge, project schema and cloud API are versioned independently.

## 4. Technology direction and decision gates
- Python 3.12+: SDK and tooling.
- PySide6: desktop shell; verify distribution/license requirements.
- Editor: compare QScintilla and embedded Monaco for completion, IME, diagnostics and license.
- ADB: PC transport over USB and supported Wi-Fi.
- Kotlin + Android SDK: Android host.
- Embedded CPython candidates: evaluate CPython embedding, Chaquopy or custom build. Do not commit before native-wheel/ABI coverage, licensing, app size and debugger spike.
- OpenCV: template/color operations; benchmark phone CPU/memory.
- OCR: compare ML Kit, Tesseract and PaddleOCR for languages, offline use, size, privacy and license.
- Object detection: evaluate ONNX Runtime/TFLite and model export; measure latency and size.
- Optional cloud: FastAPI, PostgreSQL, Redis and S3-compatible storage.
- CI: GitHub Actions for Python, Windows and Android builds.

## 5. SDK contract
Proposed public namespace: from mobibot import device, vision, ocr, app, runtime.

Illustrative calls (not yet implemented):
    phone = device.connect(serial="DEVICE_SERIAL")
    caps = phone.capabilities()
    phone.tap(420, 860)
    phone.swipe((400, 1200), (400, 350), duration=0.45)
    shot = phone.screenshot()
    match = vision.find_image(shot, "assets/continue.png", threshold=0.88)

Requirements: explicit timeout/cancellation; typed result/error; coordinate-space declaration; screenshot dimensions/orientation/timestamp/device identity; capability check before platform action; sync/async semantic equivalence; never report success when OS denied action.

## 6. PC-assisted execution
Desktop discovers ADB devices. Each device has isolated session/run ID. Scripts initially run in managed child processes. ADB calls use argument arrays, not interpolated shell commands. Screenshot streaming is asynchronous and bounded. Device disconnect cancels or produces typed connection-lost result. Wi-Fi pairing follows Android authorization flow.

## 7. On-device runtime
Kotlin owns lifecycle and permissions; Python requests capabilities through a versioned bridge.
- RuntimeHost: interpreter lifecycle, project loading and shutdown.
- AccessibilityAdapter: user-enabled service for supported UI semantics/actions.
- ProjectionAdapter: MediaProjection consent and capture.
- ForegroundExecution: foreground service/notification where eligible.
- OverlayController: optional visible pause/stop controls.
- StorageAdapter: app-scoped storage and Storage Access Framework.
- AppAdapter: allowed app launch and metadata.

Bridge messages contain protocol_version, request_id, run_id, capability, operation, arguments, deadline_ms and structured result/error. Calls are bounded and cancellable. Large images should use binary/file-descriptor transport rather than base64 JSON when practical.

## 8. Vision
Normalize orientation, density, crop and color-space metadata. Template matching returns score/bounds/ROI. Color search supports tolerance and connected regions. OCR exposes language, text boxes and confidence. Object detection exposes labels, confidence and model version. Use versioned screenshot fixtures for regression tests.

## 9. AI architecture
Intent parsing -> clarification -> typed task graph -> SDK/API grounding -> code generation -> AST/dependency validation -> capability/policy evaluation -> user approval -> execution -> observation -> failure classification -> proposed patch and regression tests.

AI may only access project/device context authorized for the task. It cannot grant Android permissions or invoke arbitrary shell commands. Sensitive actions require confirmation.

## 10. Cloud plane
Later services: identity/workspaces/RBAC; device enrollment/revocation; project/script registry; scheduler/queue; heartbeat/capability inventory; artifact/log storage; audit and usage metering. Tasks are signed, scoped, expiring and idempotent. Secrets are encrypted.

## 11. Versioning
Track Python SDK, desktop app, Android runtime, native bridge protocol, project manifest schema and cloud API separately. Breaking SDK changes require migration notes and deprecation policy.

## 12. Risks
Embedded Python ABI/package compatibility; Android background limits and OEM battery policies; Accessibility behavior variation; MediaProjection consent/lifecycle; OCR/model size and latency; desktop coordinate transforms; AI nondeterminism and unsafe scripts. Each requires a documented spike or acceptance test.
