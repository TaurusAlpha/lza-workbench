# LZA Workbench

LZA Workbench is a local Web and CLI application for initializing and operating customer-specific
AWS Landing Zone Accelerator (LZA) workspaces.

Customer workspaces and deployment artifacts live outside this repository. The repository contains
the application, tests, bundled installer templates, starter LZA configuration, and workspace
examples.

## Development Setup

Run the commands in this section from the repository root.

Use `make` to build the Workbench Python distributions and the registry container image.
Use `make docs` to regenerate the architecture document and the repository map.
Use `make up` to build and start the local registry, then open
[http://127.0.0.1:8081](http://127.0.0.1:8081).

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
uv tool install --reinstall ./workbench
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
| `lza worker bind` | Bind the workspace customer to the local worker. | `--workspace-dir`, `--worker-label` |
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

Use a trusted HTTPS registry, including for local worker testing. The default loopback HTTP
server needs a TLS endpoint for worker use. Configure the workspace link and administrator
credential above. Authenticate to AWS separately using the workspace profile.

```sh
lza worker bind --workspace-dir /absolute/path/to/workspace --worker-label laptop
lza worker run
```

Omit `--workspace-dir` inside the workspace. Repeat bind for other customers of the same
registry. Bind reads the customer ID from the workspace. It creates a private, user-owned
`~/.config/lza-workbench/worker.yaml` (0600) outside the workspace. Example configuration

```yaml
worker_id: 82d936bfd40042b8ace68ebc945f3c23
worker_label: laptop
registry_url: https://registry.example.com
default_allowed_job_types: [status.publish]
customers:
  example-customer:
    workspace_dir: /absolute/path/to/workspace
```

Optional per-customer `aws_profile` and `role_arn` override workspace settings locally.
Set `allowed_job_types: []` on a binding to disable it. Review and edit the file locally to
move a binding. Restart the worker after changes. Use a non-sensitive label. The ID and
label are informational. Only trusted administrators should operate workers because the shared
bearer grants full administrator access.

Choose **Publish status now** on customer detail. The worker polls every 3–5 seconds when
idle and processes one job at a time. It checks the registry URL, customer, account, home
region and installer stack name, verifies AWS identity and publishes without updating local
state or templates. Ctrl+C or SIGTERM stops polling after the current job. If a lease expires,
check snapshot history before requesting a fresh publication. An upload already in flight
may have succeeded. Direct CLI use remains independent of the worker.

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
