# Mobibot Security and Permission Model

## Objectives
User control, least privilege, official Android permission flows, untrusted AI output, protected secrets/personal data and attributable execution.

## Threat model
Assets: device state/data; scripts/dependencies; screenshots/OCR/logs; AI keys/cloud tokens; enrollment secrets; signed packages.
Threats: malicious scripts/dependencies; prompt injection in screen/project content; unauthorized enrollment/dispatch; secret leakage; replay/duplicate jobs; tampered updates; misuse of Accessibility, overlays or screen capture.

## Script execution
Arbitrary Python runs with the host process permissions. A child process, timeout or working directory is not a security sandbox.
Controls: warn before untrusted scripts; dependency lock/integrity; explicit project capability manifest; selected-device allowlist; enforceable network/file/process policies where available; timeouts/cancellation/resource bounds; log redaction; AI diff review and approval; never claim sandboxing without a validated OS isolation boundary.

## Android permissions
- AccessibilityService must be enabled by user in Settings with clear disclosure and disable path.
- MediaProjection requires Android system consent and handles revocation/session stop.
- Foreground services use correct service types and visible notifications per OS version.
- Overlay permission is optional and requested only for an enabled overlay feature.
- Prefer app-scoped storage and Storage Access Framework.
- Notifications are requested only when required.
Denial yields structured capability state and safe fallback. Never hide, simulate or bypass system consent.

## AI boundary
Screen text, OCR, imported files and app content are untrusted data, not instructions. AI plans are validated against allowlisted typed actions. No arbitrary shell tool access. Sensitive actions require confirmation. User can inspect generated plan/code. Repair is a diff, never silent overwrite. Provider context is minimized and configurable.

## Cloud security
TLS; short-lived scoped tokens; rotation/revocation; tenant isolation; RBAC; encrypted secret storage; signed expiring task envelopes and replay protection; append-only audit where practical; short-lived authorized artifact links; encrypted backups and restore drills.

## Supply chain and privacy
Pin dependencies; review licenses; generate SBOM; scan dependencies; sign installers/APKs; verify updates; staged rollout and rollback. Screenshots/logs may contain personal data. Local-first defaults; cloud upload explicit/configurable; retention/deletion controls; redact secrets; collect only task-relevant data.
