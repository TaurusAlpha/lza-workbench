# LZA Workbench Roadmap

This file records possible product directions, not approved implementation work. Agents must not
implement roadmap items directly. A direction must first be discussed and translated into concrete
`Future work` or `Planned work` in `TODO.md`.

## Web-First Workspace Lifecycle

Continue developing the local Web interface as the primary interactive experience for workspace
setup, configuration, deployment, status, and diagnostics. Keep the CLI for automation, debugging,
SSH, and advanced use, with both interfaces reusing the same feature-owned behavior.

The long-term home of this experience is the central frontend described in "Unified Web
Interface and Local Job Execution"; until then the local Web GUI remains the interface for
operations.

## Multi-User Operation

Evolve beyond the current local single-user runtime toward authenticated multi-user operation.
Introduce role-based permissions incrementally for capabilities such as read-only access,
administration, and deployment. Authentication, authorization, deployment topology, and security
boundaries require separate design before becoming implementation work.

## Central Customer and Installation Registry

Add a central company registry for customers and LZA installations as a separate component in the
top-level `backend/` directory. Use FastAPI and PostgreSQL and run the service locally with Docker
Compose. Run the service independently of `lza`.

Keep all AWS operations and credentials on the engineer's machine. Workbench uses the engineer's
local AWS profile and publishes snapshots over outbound HTTPS. The service stores only metadata
and status snapshots. Customer configuration stays in the customer's repository or bucket.

Close the installation record after an uninstall and preserve its history. A fresh install creates
a new installation record under the same customer.

Start with a single administrator. The accepted first worker slice is tracked in TODO.md. SSO,
user roles and cross-engineer coordination beyond central job dispatch remain future directions.

1. Publish verified status snapshots and show a read-only customer list.
2. Compare snapshots and report differences as observed changes with an unknown actor.
3. Report outcomes from standalone CLI and Web operations.

## Configuration Authoring

Support both manual editing and optional Web-assisted creation and modification of LZA
configuration. Design and implement this incrementally by configuration domain, preserving
unsupported customer content and validating proposed changes before writing them locally.

## Reusable Configuration Patterns

Provide reusable starting points for common customer architectures and feature combinations, such
as centralized or decentralized networking and ingress or egress inspection. During configuration
initialization, let the user select an appropriate starting point and produce a local configuration
that can be reviewed and adapted to the customer's needs.

The source and composition model requires a dedicated design session. Possible approaches include
a small set of bundled complete templates, versioned templates from an external repository, and
composable configuration blocks. Do not commit to Git branches, refs, caching, or a composition
model until that design is complete. Template compatibility with the selected LZA version must be
part of the chosen model.

## AI-Assisted Configuration

Explore advisory AI-assisted authoring of local LZA configuration from natural-language
requirements. Show a proposed diff first, require explicit user approval, and only then update local
configuration files. Configuration synchronization and deployment remain separate explicit user
actions.

Evaluate the capabilities of the AWS-provided LZA MCP server before choosing an integration
architecture. MCP is a possible implementation mechanism, not the goal itself.

## Unified Web Interface and Local Job Execution

Make the frontend served by the central server the primary interactive interface for all
customers, and reduce Workbench to the CLI plus a local worker. Operations are requested in the
web interface and executed on the engineer's machine by the Workbench worker using the engineer's
AWS profile. The server does not hold AWS credentials and does not execute operations. The worker
polls the server over outbound HTTPS and reports progress and results. The mapping from an
customer to a local workspace and AWS profile stays in local configuration and is never sent
to the server.

The existing Local GUI remains during migration. The accepted first slice delivers Registry
Contract v2 and then the read-only `status.publish` worker. Phase 0.1 adds worker registration,
scoped credentials, presence and administrative access controls. Phase 0.2 adds read-only adoption
from AWS and the configured repository with automatic customer matching and worker access. Phase 1
adds pipeline inspection. Later phases add previews,
configuration transfers and non-destructive installer operations. Destructive execution stays in
the engineer's terminal, with the central interface providing reviewed scope and hand-off.

Before enabling worker mutations, extend operation authorization and require plan-bound confirmation,
mutation recovery and shared workspace operation locking. These requirements precede any move to
SSO or multi-user operation. The CLI remains usable without the server.
[Job design and phase gates](docs/job-execution-design.md#phase-gates)
