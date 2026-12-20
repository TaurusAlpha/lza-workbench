# AI Agent Instructions

## Context

- Read only files relevant to the task. Use `PROJECT.md` as the architectural source of truth, `README.md` for development guidance, and `TODO.md` when planned or unresolved work is relevant.
- Before searching source files, grep `.repomix/repo-map.md` by module path or symbol. Do not load the entire index. If missing, run `make docs`.
- Select the component by runtime ownership: `workbench/` (local Python tool and AWS operations), `backend/` (registry API and persistence), `frontend/` (React UI), or `deploy/` (container deployment). Inspect other components only when the task crosses their boundaries.
- Avoid reading generated files, lock files, `node_modules/`, and `dist/` unless necessary for the task.

## Implementation

- Implement only the requested task; avoid unrelated refactoring, speculative functionality, and unnecessary dependencies.
- Follow `PROJECT.md` and the configured import-linter contracts. Prefer existing patterns unless they compromise code quality.
- Prefer Python over shell when practical.
- Do not add compatibility with earlier application versions, database schemas, snapshot formats, workspace metadata, or API contracts unless explicitly requested. Do not reset or modify an existing database without explicit approval.
- Keep a single fresh Alembic baseline (`0001_registry`) during greenfield development. Normal startup must never automatically reset a database; local dev resets require explicit `make reset`, which invalidates existing worker credentials and requires re-enrollment.
- Keep `workbench/` and `backend/` independent: no cross-imports or deduplication of the two snapshot contract implementations (see `docs/registry-contract.md`).
- After changing the backend API contract, regenerate frontend types with `npm run generate:api`.

## Code Quality

- Prefer simple, explicit, DRY code with clear ownership, descriptive names, and straightforward control flow. Preserve precise project-specific terminology when renaming symbols.
- Keep modules and functions cohesive. Extend the owning module or split distinct responsibilities when doing so improves readability, reuse, or navigation. Do not optimize for minimum file or line count, or extract a module solely for one small function.
- Avoid deep nesting, clever expressions, and unnecessary indirection. Introduce abstractions only to remove meaningful duplication or establish a real boundary.
- Prefer a module over a single-implementation-file subpackage unless a real boundary or accepted near-term design justifies the package.
- Give every Python module a concise purpose docstring, preferably one line. These docstrings are canonical for generated repository indexes; do not duplicate them in comments. Mixed responsibilities require structural improvement, not longer descriptions.
- Prefer clear names, signatures, and types over function or class docstrings. Add brief docstrings, regardless of visibility, only for non-obvious responsibilities, domain meaning, side effects, preconditions, invariants, or usage details.

## Versioning

- Bump each affected Python application's `project.version` once per completed task that changes runtime behavior. Use PATCH for fixes and compatible improvements, MINOR for new functionality and breaking changes during `0.x` development. After `1.0`, breaking changes require a MAJOR bump. Any MAJOR bump requires explicit approval.
- Do not bump versions for documentation, tests, formatting, or behavior-preserving refactoring alone.
- Synchronize the corresponding `uv.lock` using `uv lock`. Do not create Git tags or releases unless explicitly requested.

## Validation and Testing

- Do not run lint, complexity, architecture, or test tools, or add tests, unless explicitly requested. Required generation and lock synchronization commands are not validation tools.
- Treat tool findings as diagnostic input. Fix real correctness, architecture, readability, or maintainability issues rather than optimizing for static-analysis scores.
- Requirements and runtime behavior define correctness; tests support them. Never alter production APIs or introduce hooks, branches, or indirection solely for testing. Update or remove existing tests that assert intentionally obsolete behavior.
- Prefer tests for deterministic domain logic, schemas, regressions, and architectural boundaries. Avoid extensive mocking of AWS APIs, boto3, Git subprocesses, or other external systems.
- Never run AWS-mutating commands during verification.

## Documentation

- Update documentation only when the requested change materially affects documented behavior or architecture. Maintain source docstrings as part of normal code changes.
- Run `make docs` after adding, removing, or moving an application module, or materially changing its responsibility and purpose docstring. Do not regenerate it for unrelated implementation changes.

## Phase completion and documentation maintenance

Apply these requirements proportionally. Review and remove code superseded by the phase.
Reconcile architecture and documentation, regenerate affected indexes, API types and lockfiles,
and record outstanding verification and unresolved decisions. Stop at the phase boundary before
starting the next phase.

- Remove obsolete information. Preserve active technical knowledge, including unresolved decisions,
  known defects, security constraints, recovery requirements and unverified acceptance criteria.
- Remove completed TODO items only after preserving durable requirements in the canonical docs.
- Keep active specifications, migration inventories and reusable review instructions. Before
  deleting any document, verify that all still-relevant content survives elsewhere with equivalent
  meaning and sufficient detail.
- Keep documentation changes proportional to the implementation. Never optimize for arbitrary line,
  byte or token counts. Prefer precise technical documentation to summaries that weaken requirements.
- Preserve approved architectural decisions. Surface conflicts among the source, the design and
  prior approvals for owner review.

## Responses

- Be concise and information-dense. Report decisions, material findings, changes, assumptions, and blockers without restating the task or explaining obvious details.
