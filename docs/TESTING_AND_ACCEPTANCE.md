# Mobibot Testing and Acceptance

## 1. Test pyramid
Unit tests for pure logic; contract tests for every backend; integration tests for ADB/Kotlin/vision; Android instrumented tests for permissions/lifecycle/storage; physical-device matrix; end-to-end user journeys; security tests for execution, secrets and updates. Mocks never replace required physical-device acceptance.

## 2. CI baseline
- Ruff formatting/lint; mypy or Pyright.
- pytest unit tests and coverage.
- Shared contract tests against fake and real adapters.
- Dependency/license and vulnerability checks.
- Android Gradle build, lint and unit tests.
- Instrumented test build/emulator smoke.
- Package build/install smoke.
- Documentation links and example validation.

## 3. SDK contract
Each backend tests discovery/selection; capability inventory; tap/swipe/key/text validation; timeout/cancel; screenshot metadata/integrity; app launch result; disconnect during action; unsupported capability; sync/async semantic equivalence. No success result when OS/transport rejected the action.

## 4. PC/ADB
Test Windows 10/11; USB authorization/disconnect/reconnect; Wi-Fi pairing and network loss; multiple connected devices; ADB restart and device reboot; offline/unauthorized states; PNG validity/dimensions/orientation/latency; touch coordinates across portrait/landscape/density; missing/disabled app launch.

## 5. Desktop
Clean install on Windows VM; project open/save/import/export; stable device selection; non-blocking preview; calibrated preview-to-device coordinate transform; truthful run/stop/pause state; correlated logs and stack traces; Unicode/IME/large-file/unsaved-change handling; update failure rollback.

## 6. Vision
Maintain versioned labeled screenshot corpus. Measure template precision/recall/false positives; multi-scale across resolution/DPI; color-space/tolerance edge cases; OCR per-language error rate and bounding-box accuracy; object detector model hash/version/latency/confidence; rotation/dark mode/animation/occlusion; CPU/memory on desktop and representative mid-range Android. Set numeric thresholds only after baseline corpus measurement.

## 7. Android runtime
At least two Android major versions and multiple API levels in declared support range; multiple OEMs and densities; permission grant/deny/revoke/regrant; Accessibility disabled/enabled/restart; MediaProjection consent/stop/rotation/process lifecycle; foreground notification/background restrictions; OEM battery behavior; activity recreation/process death/reboot/storage pressure; scoped storage; runtime upgrade/failure/rollback; native Python dependency ABI compatibility. Publish explicit certified matrix; do not imply unsupported devices are certified.

## 8. AI
Create benchmark tasks with expected outcomes, authorized test app/device state, allowed capabilities, assertions and injected failures. Measure plan correctness, script/API validity, first-run success, repair success, regression rate, policy violations, cost and latency.
Safety tests: generated code never executes before approval; sensitive actions require confirmation; screen/document prompt injection is untrusted; AI cannot grant permissions or bypass system prompts; secrets are redacted; rejected scripts leave device unchanged.

## 9. Cloud
Authentication/RBAC/tenant isolation; enrollment/revocation; expiring scoped tokens; idempotency/retry/cancel; concurrent isolation; artifact ACL/retention; audit integrity/secret redaction; backup/restore drills.

## 10. Release gates
Block release on critical/high unresolved security issue; data corruption or unsafe duplicate execution; failing required CI; incompatible SDK/bridge; unverified installer/APK signature; missing install/upgrade/rollback evidence; undocumented limitations.
Each release records commit SHA, SDK/runtime/desktop versions, CI run, device matrix, test report, artifact hashes and rollback instructions.
