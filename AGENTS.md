# AI Agent Instructions

## Context

- Read only the files needed for the task.
- Read `PROJECT.md` when architecture or repository conventions are relevant.
- Read `TODO.md` only when the task depends on planned or unresolved work recorded there.
- Use `.repomix/repo-map.md` as a compressed signature-level codebase index before searching individual source files. Grep it by module path or symbol name to locate the relevant section; do not load the full file into context. If missing (it is gitignored), run `make repo-map` to generate it.
- Inspect broader repository context only when needed to understand ownership, dependencies, or existing patterns.

## Rules

- Implement only the requested task.
- Do not introduce backward compatibility with earlier application versions, database schemas,
  snapshot formats, workspace metadata, or API contracts unless the project owner explicitly
  requests it. Do not reset or modify an existing database unless explicitly requested.
- Do not expand scope, refactor unrelated code, or add speculative functionality.
- Prefer Python over shell when practical.
- Customer projects live outside this repository.
- Do not introduce dependencies unless clearly required.
- Prefer existing project patterns, but do not preserve poor structure merely for consistency.

## Validation

- Do not run lint, complexity, architecture, or test tools unless explicitly requested.
- Treat findings from `ruff`, import-linter, complexipy, pytest, or other validation tools as diagnostic input.
- Fix findings only when they identify a real correctness, architecture, readability, or maintainability problem.
- Do not restructure coherent code solely to satisfy complexity metrics or static-analysis scores.

## Testing Policy

Tests support runtime behavior; they do not define it.

- Do not add tests automatically unless explicitly requested.
- Do not change production APIs, add branches, callbacks, hooks, or indirection solely for tests.
- Requirements and real runtime behavior are the source of truth.
- Update or remove tests that assert intentionally obsolete behavior.
- Prefer tests for deterministic domain logic, schemas, regressions, and architectural boundaries.
- Avoid extensive mocking of AWS APIs, boto3, Git subprocesses, or other external systems.

## Responses

- Be terse and information-dense.
- Prefer short bullets or fragments when full prose adds no value.
- Report only decisions, material findings, changes, and blockers.
- Do not restate the task or explain obvious implementation details.
- State material assumptions.

## Code Quality

Optimize for code that is easy for a human to read, change, and debug.

- Prefer simple, explicit, DRY code with clear ownership.
- Keep functions and modules focused on a coherent responsibility.
- Modify an existing module when the logic belongs there; create a focused module when it improves cohesion, reuse, or readability.
- Do not optimize for minimum file count or minimum line count.
- Avoid duplicated logic, large mixed-responsibility modules, deep nesting, clever expressions, and unnecessary indirection.
- Introduce abstractions only when they remove meaningful duplication or establish a clear architectural boundary.
- Use descriptive names and straightforward control flow.
- Split a module when it contains distinct responsibilities or becomes difficult to navigate. Do
  not create a separate module solely to isolate one small function.
- Prefer a module over a single-implementation-file subpackage. Create the subpackage when it owns
  multiple cohesive modules, establishes a real boundary, or an accepted near-term design requires
  that structure; possible future growth alone is not sufficient.

### Architecture

- Keep interface-specific presentation in `interfaces.cli` and `interfaces.web`.
- Keep workspace, installer, configuration, pipeline, and status rules and workflows in their owning feature packages.
- Keep `infrastructure.aws` and `infrastructure.github` focused on external service integration rather than workspace or feature policy.
- Preserve the architecture enforced by the configured import-linter contracts.
- Do not create generic `core`, `utils`, or `helpers` modules when a clear owner exists.

## Repository Specifics

- Customer workspaces live outside this repository.
- `lza-workspace.yaml` is declarative configuration; `.lza/state.json` stores runtime/execution metadata.
- All boto3 sessions and clients are created through `AwsClientFactory` (`AwsExecutionContext`).
- Local workspace structural readiness is enforced through `WorkspaceCapability` / `WorkspaceAssessment`; AWS-only operations accept explicit feature inputs and `AwsExecutionContext` without requiring a local workspace.

## Documentation

- Update project documentation only when the requested change materially changes documented behavior or architecture.
- Run `make file-architecture` after adding, removing, or moving an application module, or after
  materially changing a module's responsibility and purpose docstring. Do not regenerate it for
  unrelated implementation changes.
- In-code docstrings follow the Code Clarity Convention below and should be maintained as part of normal source changes.

## Code Clarity Convention

- Every Python module must have a concise purpose docstring describing its responsibility. Prefer one line, but allow slightly more detail when strict brevity would remove information needed to distinguish the module's role.
- For functions and classes, prefer clear names, signatures, and types over explanatory docstrings.
- Use descriptive names and straightforward control flow.
- When renaming for clarity, make the new name more specific to the symbol's actual responsibility in this project, not more generic or textbook-like. Replacing a precise project-specific name with a broader technical term is a regression, even if the new name appears cleaner.
- Add a function or class docstring only when it communicates useful information that is not obvious from the name and signature, such as a non-obvious responsibility, side effect, precondition, invariant, or domain meaning.
- Visibility does not determine whether a function or class needs a docstring; usefulness does.
- Keep purpose docstrings brief. Do not document parameters, return values, or implementation details unless they add information needed to understand correct use.
- Do not add docstrings that merely restate the symbol name.
- If a concise purpose description exposes genuinely mixed or unrelated responsibilities, treat that as a code-structure concern rather than hiding it behind a longer docstring.
- Treat module purpose docstrings as the canonical descriptions used for generated repository indexes and maps. Do not maintain duplicate purpose descriptions in nearby comments solely for indexing.

## Repository map

| Folder | What it is | Runs where |
|---|---|---|
| `workbench/` | The `lza` tool: CLI, the current local Web GUI (`interfaces/web`, to be replaced by `frontend/`), and the outbound snapshot channel (`interfaces/agent`). Talks to AWS with the engineer's profile. | Engineer's machine, not in Docker |
| `backend/` | FastAPI + PostgreSQL. Keeps the customer-centric registry: customers, generations, snapshots. No AWS access. | Docker (`server` container) |
| `frontend/` | React + TypeScript page for the backend. Calls the backend's HTTP API at runtime; its TypeScript types are generated from the backend's OpenAPI. | Built into the `server` image |
| `deploy/` | Dockerfile and docker-compose for the `server` and PostgreSQL containers. | — |

Rules:

- Pick the folder by where the code runs, then by technology. Do not read other folders for a task.
- `workbench/` and `backend/` never import each other. The only shared point is the snapshot
  contract (two copies and one contract test; see docs/registry-contract.md). Do not deduplicate it.
- Do not read generated or lock files: `frontend/src/api.generated.ts`,
  `package-lock.json`, `uv.lock`, `node_modules/`, `dist/`.
- After changing the backend API, regenerate frontend types with `npm run generate:api`.
- Never run AWS-mutating commands during verification.