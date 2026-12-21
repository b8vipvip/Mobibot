# Mobibot Engineering Workflow

## Branching
Use main as protected integration branch. Each independent change starts from latest main. Naming: feat/area-short-name, fix/area-short-name, docs/short-name, test/short-name. Keep PRs focused. Never commit binaries, credentials, device dumps or personal screenshots.

## Pull request requirements
Every PR states problem/scope, user-visible behavior/API changes, architecture impact, tests and exact results, real-device evidence for device behavior, screenshots/recording for UI changes, permission/security impact, known limitations and documentation updates.

## Quality gates
Lint/type checks and unit/contract tests pass; relevant integration tests pass; Android changes build and pass instrumented tests; device-dependent changes include physical-device evidence; no secrets, unreviewed licenses or high-risk dependencies; public SDK changes include docs and compatibility tests.

## Definition of done
1. Implementation exists in repository.
2. Tests cover success, failure and boundaries.
3. Required CI passes.
4. Acceptance evidence is recorded.
5. Documentation is updated.
6. Errors and diagnostics are actionable.
7. Security/privacy impact is reviewed.
8. PR is merged under repository protection rules.

An issue update, mockup or untested code is not completion.

## Commit and release
Use descriptive conventional commits. Version SDK, desktop, Android runtime and bridge protocol independently. Release artifacts are reproducible and signed. Record commit SHA, CI run, test matrix, artifact hashes and rollback path.
