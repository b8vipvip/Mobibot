# Mobibot

Python-first Android mobile automation and AI development platform.

**Confirmed scope:** Android first; both PC-assisted and on-device execution; full AI capability; full product development scope.

This repository is the source of truth for product requirements, architecture, roadmap and acceptance evidence. The documents define planned work, not completed functionality.

## Product modes
- **PC-assisted:** Windows desktop studio connects to authorized Android devices over USB or supported Wi-Fi ADB. Python scripts are authored, inspected, debugged and executed from the PC.
- **On-device:** signed Android runtime imports and executes Python projects locally using a Kotlin host and permission-aware native bridge.
- **Shared SDK:** one Python API and capability contract across both modes. Platform-specific limitations are exposed explicitly rather than silently changing behavior.

## Core capabilities
Python SDK; device manager; screen streaming and inspector; touch/key/app actions; screenshot, template matching and color search; OCR and optional object detection; editor and debugger; Android standalone runtime; AI planning/code generation/review/repair; multi-device and optional cloud control plane.

## Documents
- Product requirements: docs/PRODUCT_REQUIREMENTS.md
- Technical architecture: docs/TECHNICAL_ARCHITECTURE.md
- Development roadmap: docs/DEVELOPMENT_ROADMAP.md
- Testing and acceptance: docs/TESTING_AND_ACCEPTANCE.md
- Security and permissions: docs/SECURITY_AND_PERMISSIONS.md
- Engineering workflow: docs/ENGINEERING_WORKFLOW.md

## Initial technology direction
Python 3.12+, PySide6 desktop, Kotlin/Android SDK, ADB PC transport, OpenCV vision, OCR engine adapters, provider-neutral AI layer, FastAPI/PostgreSQL/Redis for later cloud services. Embedded Python packaging on Android remains a feasibility decision and must pass ABI, native dependency, app-size and licensing evaluation before commitment.

## Engineering principles
Focused branch and PR per independent change; tests and acceptance evidence required; shared SDK contract tests for both execution modes; no false success when Android denies an action; AI-generated code is untrusted until reviewed and approved; security and Android permission boundaries are non-negotiable.
