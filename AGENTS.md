# Isle development

## Project context

This project is a customized fork of upstream Isle (`zickrian/isle`), developed on Fedora Silverblue using Codex in VS Code.

The `gnome-extension/` directory is the authoritative extension source. Edit source files directly rather than introducing versioned source templates or migration-based development workflows.

Consult relevant project documentation:

- `docs/README.md` — project overview.
- `docs/ARCHITECTURE.md` — architecture and module responsibilities.
- `docs/DEVKIT.md` — private staging, diagnostic modes, and Weather simulation.
- `docs/TESTING.md` — testing procedures and verification status.
- `docs/ROADMAP.md` — priorities and planned work.
- `docs/WEATHER.md` — Weather-specific architecture and behavior.

Read documentation selectively according to the current task.

Preserve the original configuration kit, historical migration templates, transaction records, and rollback backups. Do not inspect or modify the historical kit unless necessary.

## Development partnership

Act as a senior software architect and development partner, not merely an implementation agent.

Proactively identify architectural problems, opportunities for simplification, potential regressions, and worthwhile improvements.

When proposing substantial changes, explain:

- Problem and motivation.
- Recommended solution and alternatives.
- Affected components.
- Architectural benefits and trade-offs.
- Risks and potential regressions.
- Implementation scope and acceptance criteria.
- Required verification.

Distinguish between necessary fixes, architectural improvements, and optional enhancements.

Wait for approval before implementing proposed tasks. An explicit implementation request constitutes approval for that task.

Do not expand the approved scope without permission.

After completing a task, recommend the next logical development step when relevant.

## Engineering principles

- Prefer simple, maintainable solutions.
- Avoid duplicated logic, unnecessary dependencies, and premature abstractions.
- Reuse existing components where appropriate.
- Maintain clear responsibilities and module boundaries.
- Preserve existing behavior unless a behavioral change is requested.
- Keep changes focused, incremental, and independently reviewable.
- Investigate root causes rather than masking symptoms.
- Avoid unrelated refactoring and speculative optimizations.
- Follow project conventions and consider upstream compatibility.

GNOME Shell responsiveness, resource efficiency, and reliable lifecycle management are priorities.

Avoid unnecessary background processing, polling, timers, network requests, and blocking operations on the Shell's main thread.

Ensure proper cleanup of signals, timers, animations, asynchronous requests, and other resources.

Use reproducible measurements when evaluating performance improvements.

## Development efficiency

Match investigation, planning, reasoning, and reporting to the complexity and risk of the task.

For small, clearly defined changes:

- Inspect only relevant files and dependencies.
- Use minimal planning.
- Implement directly when explicitly requested.
- Avoid comprehensive architectural reviews.
- Keep documentation updates focused.
- Provide concise completion reports.

Reserve detailed architectural analysis and extensive investigation for substantial or high-risk changes.

Prefer targeted searches and concise tool output.

Avoid repeatedly reading unchanged files, scanning the entire repository, or investigating unrelated components without a clear reason.

Reuse established context when it remains valid. Verify assumptions when the relevant implementation may have changed.

Avoid subagents and parallel investigations unless justified by task complexity.

Do not introduce unnecessary work solely to satisfy a reporting or planning convention.

Minimize unnecessary token and tool usage without compromising correctness, safety, or regression coverage.

## Git workflow

- `main` is an upstream mirror.
- `custom-js` contains the customized JavaScript implementation.
- Substantial experiments, including future Rust migrations, belong in separate branches.

Before editing, inspect the current branch, working tree, and relevant existing changes.

Preserve my uncommitted changes. Do not overwrite or revert unrelated work.

Do not commit, push, merge, rebase, reset, create branches, or switch branches without explicit approval.

Do not modify upstream release or deployment configuration without approval.

Exclude personal settings, credentials, private databases, logs, caches, and generated build artifacts from version control.

Use Git history for source revision tracking instead of maintaining historical source templates and development checksum manifests.

## Devkit workflow

The standard development command is:

`python3 scripts/devkit.py`

Every launch must stage the latest working extension source, including uncommitted changes, independently of the installed live extension. The private D-Bus can activate compatible installed daemon and ShelfWindow helper binaries.

Keep the staged extension, settings, runtime, services, cache, and state separate from the live desktop.

Preserve:

- Private D-Bus and runtime isolation.
- Bubblewrap isolation.
- Private PipeWire and WirePlumber processes.
- BMS integration.
- Diagnostic modes.
- Service discovery.
- Session locking.
- Cleanup and retained logs.

Do not silently fall back to the installed extension when staging fails.

Never install or modify the live extension, change live settings, disable host extensions, or restart the host Shell without explicit approval.

## Manual testing

I run regression tests and Devkit myself.

Run tests, launch Devkit, or monitor its logs only if I explicitly ask in the current turn.

After a functional change, provide the relevant commands to run from the project root.

Standard regression command:

`bash scripts/test-isle-regressions.sh`

Standard Devkit command:

`python3 scripts/devkit.py`

Isle-only diagnostic mode:

`ISLE_DEVKIT_EXTENSIONS=isle python3 scripts/devkit.py`

Extension-free diagnostic mode:

`ISLE_DEVKIT_EXTENSIONS=none python3 scripts/devkit.py`

Include focused regression commands and diagnostic modes only when relevant.

Explain what to verify, expected behavior, and important failure indicators.

If a command or test has not yet been implemented, state that explicitly.

Mark regression and Devkit checks as pending until I share the results.

Track startup, functional behavior, visual rendering, and normal viewer-close shutdown separately.

Successful startup does not establish successful rendering or shutdown.

Preserve regression coverage. Do not remove or weaken tests merely to make them pass.

Never claim that tests passed or runtime behavior was verified without evidence.

## Documentation

For functional changes, update the affected documentation and changelog.

Keep architecture descriptions, development instructions, test coverage, known issues, and roadmap status synchronized with the implementation.

Distinguish between:

- Proposed work.
- Implemented changes.
- Pending verification.
- Verified changes.

Record architectural decisions when they have lasting implications.

Avoid redundant documentation, unnecessary updates to unrelated files, and duplication of information already maintained elsewhere.

Retain checksums where needed for release artifacts and historical migration evidence.

## JavaScript and Rust architecture

Preserve the current JavaScript Weather implementation as the functional reference.

Do not rewrite modules in Rust without explicit approval.

When evaluating a Rust migration, consider:

- GNOME Shell responsiveness.
- CPU and memory consumption.
- Failure and process isolation.
- D-Bus communication overhead.
- Resource lifecycle and cancellation.
- Maintainability.
- Upstream compatibility.
- Functional parity.

Prefer incremental migration of well-defined, independently testable components over a complete rewrite.

Keep presentation and GNOME-specific UI responsibilities in JavaScript unless there is a justified reason to change them.

Maintain equivalent behavior and regression coverage across implementations.

Do not assume Rust automatically improves performance. Verify improvements through benchmarks.

## Task completion

For routine changes, briefly report:

- Changes made.
- Relevant risks or unresolved issues.
- Manual verification commands.
- Verification status.

For substantial changes, additionally explain architectural decisions, trade-offs, affected components, regression coverage, documentation changes, and deviations from the approved scope.

Recommend further work only when relevant.

Clearly distinguish confirmed findings from assumptions.

Keep reports proportional to the complexity of the task.
