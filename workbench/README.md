# LZA Workbench

LZA Workbench is a local Web and CLI application for initializing and operating customer-specific
AWS Landing Zone Accelerator (LZA) workspaces.

Customer workspaces and deployment artifacts live outside this repository. The repository contains
the application, tests, bundled installer templates, starter LZA configuration, and workspace
examples.

## Development Setup

Run the commands in this section from the repository root.

Use `make` to print the available development targets:
- `make dev` installs all local development dependencies for Workbench, backend, and frontend.
- `make local` builds and reinstalls the `lza` CLI for the current user.
- `make up` builds and starts the local Registry at [http://127.0.0.1:8081](http://127.0.0.1:8081).
- `make check` runs Ruff, import-linter, TypeScript, and ESLint checks.
- `make docs` regenerates the architecture document and repository map.

Install the project and development dependencies:

```bash
uv --directory workbench sync --group dev
```

Run the CLI directly from the checkout:

```bash
uv --directory workbench run lza --help
```

Install the current checkout as a local command for use from customer workspace directories:

```bash
make local
```

If `lza` is not found, add the uv tool directory to the shell path:

```bash
uv tool update-shell
```

Reinstall the tool after source changes when testing the latest checkout.

Useful development checks:

```bash
uv --directory workbench run ruff check .
uv --directory workbench run pytest tests/test_package.py
# uv --directory workbench run pytest  # Full suite when needed
```

## Start a New Workspace

Create a workspace outside this repository:

```bash
lza init example \
  --workspace-dir /path/to/customers/example \
  --aws-profile example-root \
  --aws-region eu-west-1
```

Use `--dry-run` to preview the generated files. Use `--skip-aws-check` only when the configured AWS
identity cannot or should not be validated during initialization.

Continue from the new workspace directory:

```bash
cd /path/to/customers/example
lza installer init
lza config init
lza installer plan
```

When the plan is correct, deploy the installer and then synchronize and deploy the customer
configuration:

```bash
lza installer deploy
lza config deploy
lza status
```

`lza installer plan` is non-mutating. Use `--dry-run` on mutating commands when available to inspect
their planned actions.

## Import an Existing Workspace

Adopt an existing customer-owned LZA configuration:

```bash
lza import /path/to/customers/example
```

Use `.` for the current directory or `--lza-config-dir` when the configuration directory is not
`aws-accelerator-config`:

```bash
cd /path/to/customers/example
lza import . --lza-config-dir ./configuration
```

Import validates the existing configuration but does not modify files inside the customer-owned
configuration directory. Use `--dry-run` to preview metadata changes and `--repair` when existing
Workbench metadata is incomplete or corrupted.

## Local Web Interface

Start the Web interface for the current workspace:

```bash
lza ui
```

Or select a workspace explicitly:

```bash
lza ui --workspace-dir /path/to/customers/example
lza ui --no-browser --port 8080
```

The server listens on `127.0.0.1:8000` by default and is intended for local, single-user operation.
The Web interface supports workspace setup, operational status, installer settings and planning,
configuration pull/push/deploy, pipeline inspection, and LZA uninstallation. Installer deployment
itself remains a CLI operation.

## CLI Command Reference

The table lists the flags most useful to remember, not every available option. Run
`lza <command> --help` for the authoritative argument and flag list.

| Command | Purpose | Useful flags |
| --- | --- | --- |
| `lza init <customer-name>` | Create a new workspace and Workbench metadata. | `--workspace-dir`, `--aws-profile`, `--aws-role-arn`, `--aws-region`, `--lza-version`, `--dry-run`, `--force`, `--skip-aws-check` |
| `lza import [workspace-dir]` | Adopt an existing LZA configuration and create or repair Workbench metadata. | `--lza-config-dir`, `--customer-name`, `--aws-profile`, `--aws-region`, `--lza-version`, `--installer-stack-name`, `--dry-run`, `--force`, `--repair` |
| `lza ui` | Start the local Web interface. | `--workspace-dir`, `--host`, `--port`, `--no-browser` |
| `lza worker register` | Redeem a worker enrollment token at a hidden prompt. | `--registry-url` |
| `lza worker bind` | Bind the workspace customer to the local worker. | `--workspace-dir` |
| `lza worker run` | Poll for status publication jobs. | |
| `lza registry publish` | Publish a verified workspace status snapshot. | `--dry-run` |
| `lza status` | Show the overall workspace and deployment status. | — |
| `lza status installer` | Show detailed installer status. Alias: `lza installer status`. | — |
| `lza status config` | Show local/remote configuration and pipeline status. Alias: `lza config status`. | — |
| `lza installer init` | Collect and save installer parameters. | `--management-account-email`, `--log-archive-account-email`, `--audit-account-email`, `--accelerator-prefix`, `--dry-run`, `--no-save` |
| `lza installer plan` | Inspect the installer changes required in AWS. | `--dry-run` |
| `lza installer deploy` | Create or update the installer CloudFormation stack. | `--dry-run`, `--force` |
| `lza installer import` | Reconcile deployed installer parameters and template data into the workspace. | `--installer-stack-name`, `--dry-run` |
| `lza config init` | Create local LZA configuration from a bundled template. | `--template`, `--dry-run`, `--force` |
| `lza config pull` | Synchronize remote configuration into the local workspace. Alias: `download`. | `--dry-run`, `--force`, `--extract` / `--no-extract` |
| `lza config push` | Synchronize local configuration to the configured remote repository. Alias: `upload`. | `--dry-run`, `--force` |
| `lza config deploy` | Push configuration, start its pipeline, and optionally watch it. | `--dry-run`, `--no-watch`, `--verbose` |
| `lza pipeline start` | Start a configured LZA pipeline without synchronizing configuration. | `--pipeline-name`, `--dry-run`, `--allow-concurrent` |
| `lza pipeline watch` | Monitor an existing pipeline execution. | `--pipeline-name`, `--execution-id`, `--poll-interval`, `--verbose` |
| `lza uninstall` | Plan or remove the LZA solution across accounts and regions. | `--regions`, `--all-regions`, `--accounts`, `--dry-run`, `--delete-s3-buckets`, `--delete-retained-resources`, `--skip-installer`, `--skip-pipeline`, `--allow-incomplete-discovery`, `--plan-digest` |

## Workspace Files

`lza-workspace.yaml` is the declarative source of truth for a customer workspace. It stores customer
identity, AWS context, LZA version, installer settings, configuration-repository settings, and
pipeline preferences.

`.lza/state.json` stores operational information observed or produced while commands run. It is not
a replacement for declarative workspace configuration.

A typical initialized workspace starts with:

```text
example/
  lza-workspace.yaml
  aws-accelerator-installer/
  .lza/
    state.json
    logs/
```

`lza config init` creates the customer `aws-accelerator-config/` directory from the selected bundled
template.

## Configuration Synchronization

Use `lza config pull` to bring the configured remote source into the workspace and `lza config push`
to publish local configuration without starting the pipeline. `lza config deploy` performs the push
and starts the configuration pipeline.

For S3-backed configuration, archive exclusions come from `configuration.packaging.exclude` in
`lza-workspace.yaml` and the `.gitignore` at the root of the configuration directory
(`aws-accelerator-config/` by default). Use `--dry-run` to inspect synchronization before changing
local or remote content.

## AWS Authentication

LZA Workbench does not store AWS access keys or session tokens in `lza-workspace.yaml`. Use an AWS
profile, IAM Identity Center configuration, environment or workload credentials, or an external
credential source with `aws.role_arn`.

The optional `aws.account_id` acts as a safety guard: AWS-mutating operations stop when STS resolves
a different account.

## Publishing to the Registry

Use the [standalone registry](../backend/README.md) to register a customer, then add its customer ID
and the registry URL to `lza-workspace.yaml`.

```yaml
registry:
  url: https://registry.example.com
  customer_id: example-customer
```

Set `aws.account_id` and `aws.region` to the registered customer's management account and home
region. Run `lza registry publish --dry-run` from the workspace to verify the AWS context and print
the v2 JSON snapshot. Run `lza registry publish` to send it using the registry credentials below.

## Registry Credentials

Keep the registry administrator token in `LZA_REGISTRY_TOKEN` or in the per-user UTF-8 file
`~/.config/lza-workbench/registry-token` outside the workspace and repository. The environment
variable takes precedence when non-empty. Store only the token in the file and use mode `0600`.
Workbench refuses files with group or other permissions and refuses symbolic links to token files.

## Local worker

Use a trusted HTTPS Registry with the Phase 0.2 schema on a fresh database. The default loopback
HTTP server needs a TLS endpoint for worker use. Authenticate externally with an AWS profile that
has observation and configuration-read permissions. See the [acceptance runbook](../docs/phase-0-acceptance.md).
Note: running `make reset` destroys the local Registry database and invalidates existing worker
credentials, requiring re-enrollment.

1. In the registry UI, open **Workers**, enter a display name and select **Add worker**.
2. Run the register command below and paste the enrollment token at the hidden prompt. The token
   is single use and expires after 15 minutes.
3. Use [connected init](#adopt-an-existing-deployment-with-connected-init) for a new workspace.
   To link an existing workspace manually, configure its Registry link, run `lza worker bind` and
   use the **Allow access** override when access has not already been granted.
4. Start the worker. On customer detail, confirm it is online and has reported an eligible binding. Select
   **Publish status now** and wait for `succeeded`.

```sh
lza worker register --registry-url https://registry.example.com
# Manual link for an existing workspace
lza worker bind --workspace-dir /absolute/path/to/workspace
lza worker run
```

Registration saves the server-issued identity and individual credential with the local bindings
in user-owned `~/.config/lza-workbench/worker.yaml` (0600). Keep the file outside workspaces and
Git repositories. Treat it as a secret. If updating from Phase 0, move the old worker file aside
and bind each workspace again. The previous worker YAML format is unsupported.

Omit `--workspace-dir` when inside the workspace. Repeat bind for other customers of the same
registry. Optional local `aws_profile` and `role_arn` values override workspace settings. Set
`allowed_job_types: []` on a binding to disable publication. Restart after changing bindings.
Reported readiness describes the local workspace link and allowed operation. Each job still verifies
the full target and effective AWS identity.

To replace a credential, select **Revoke worker**, confirm, and select **New enrollment token**.
Stop the original process, register again against the same registry and restart. Re-enrollment
preserves the registry worker ID and customer assignments. The local register command preserves
bindings for that registry. Standalone `lza registry publish` continues to use administrator credentials.

The worker polls every 3–5 seconds when idle and processes one job at a time. Ctrl+C or SIGTERM
stops polling after the current job. If a job is interrupted, check snapshot history before
requesting a fresh publication. An upload already accepted by the registry remains valid.

## Adopt an existing deployment with connected init

Use a registered worker and a trusted HTTPS Registry. On each engineer's machine, authenticate to
AWS externally and run with a local profile and the deployment's home region. For example:

```sh
aws sso login --profile engineer-a
lza init "North workspace" --connected --aws-profile engineer-a --aws-region eu-west-1 \
  --workspace-dir /absolute/path/to/north-workspace
lza worker run
```

On the second machine, register a separate worker and repeat with that machine's profile, alias and
workspace path. Both workers connect to the same customer when STS resolves the same account and
the installer target agrees. Open **Customers**, select that customer and check **Connected workers**.
Use **Publish status now** to verify the connection.

Omit `--workspace-dir` to create a directory from the local alias in the current directory or set an
absolute `workspace_root` in local `worker.yaml` to choose a different parent. Create the parent
first. Use `--installer-stack-name` for a custom name. Connected init requires a new directory. To adopt a reinstall with a worker that already binds
that customer, stop the worker and remove the old entry from local `worker.yaml` first. Preserve
the old workspace. Retry after the Registry closure window if adoption is rejected as too early.
Use standalone `lza init` without `--connected` to work independently.

The worker reads installer status and template, then retrieves the configured S3 archive or Git
branch. It records the pull baseline before finalizing Registry access. For CodeCommit, use a
profile that resolves to the management account directly, including any role assumption in the
profile. For CodeConnection, supply `--config-repository-url` with a credential-free HTTPS or SSH
clone URL matching the reported owner and repository. Authenticate to Git externally. The CodeConnection
ARN does not provide a local Git credential.

Connected init reports masked and unavailable installer parameter names. It does not retrieve
secret values. It fails if the installer version or configuration cannot be recovered. Fix the
credentials, access, settings or target conflict and retry. If the complete workspace exists but
the final local bind failed, run `lza worker bind --workspace-dir` with that workspace path. A
Registry access block requires an administrator to restore access. Restart a running worker to
pick up the new binding.

## Uninstallation Safety

Always run an uninstallation preview first:

```bash
lza uninstall --dry-run
```

Deleting S3 buckets or resources retained by CloudFormation requires explicit flags. Review the
planned accounts, regions, stacks, buckets, and retained resources before applying the operation.

- **Discovery findings and override:** If any account, region, or AWS API call fails or is
  skipped during discovery, the preview lists structured findings and blocks execution. Proceed
  only after resolving the failures or passing `--allow-incomplete-discovery` (CLI) / checking the
  incomplete-discovery override in the Local GUI; the override is recorded in uninstall state.
- **Plan digest binding:** Both CLI and Local GUI compute a SHA-256 plan digest over the reviewed
  accounts, regions, stacks (name and ID), selected S3 buckets, selected retained resources, and
  deletion options. Dry-run previews print `Plan Digest: <digest>` on its own copyable line. Pass
  `--plan-digest <digest>` to `lza uninstall` (including with `--dry-run`) to verify that a
  locally derived plan matches a plan reviewed elsewhere before executing in the terminal; execution
  verifies the digest before deleting anything and aborts with the changed items if the deletion
  set drifted after preview.
