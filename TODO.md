# Outstanding work

## Manual acceptance

- [ ] Complete the remaining [Phase 0 acceptance checks](docs/phase-0-acceptance.md) on an isolated
  Registry. Cover browser reload, restart and expiry, worker access and revocation, and connected
  onboarding and publication with two independent AWS profiles/workspaces.
- [ ] Accept the application shell in light and dark themes, including hash navigation, sidebar
  controls, session handling, registration, history and publication.

## Frontend

- [ ] Build Increment 1.2 customer tabs and active Overview using the existing Registry contract.
  Include status publication, job polling, observed changes and distinct freshness/outcome signals.
  Keep generation IDs and lifecycle controls out of the customer card.
- [ ] Define Stale filter coverage and how to show partial fleet coverage. Use All, Failed, Stale,
  Unknown and No active installation as overlapping filters. Unfetched evidence implies neither a
  healthy nor a failed resource. See [frontend requirements](docs/frontend-design.md).
- [ ] Move reused observation and change renderers into their owning views when useful. Confirm
  whether the direct Mantine hooks dependency is needed by peers before removing it.
- [ ] Integrate Jobs and History, then capability-backed pipeline, configuration, deployment and
  installer views. Decide the scope of an Environment Context view before adding it.

## Worker capabilities

- [ ] Implement Phase 1 explicit-target pipeline inspection after the phase boundary. Cover
  execution IDs, external credential failures and bounded, redacted diagnostics.
- [ ] Implement Phase 2 pure reads and previews. Bind workspace-dependent plans to opaque binding
  revisions and report partial uninstall discovery.
- [ ] Before Phase 3 mutations, implement authorization, reviewed plans with live preconditions,
  shared local locking, durable step outcomes, recovery and post-mutation observation refresh.
  Never show `interrupted` as a pipeline status. Cover external changes when Git revisions
  are unchanged.
- [ ] Design installer recovery and terminal uninstall hand-off before their respective phases.
  Follow the [job execution requirements](docs/job-execution-design.md).

## Registry authentication and transport

- [ ] Restore mandatory TLS for remote worker traffic before using the Registry outside a trusted
  development network.
- [ ] Design multi-user management, Admin and Engineer roles, invitation-based registration and
  worker ownership.
- [ ] Design Web password management and recovery, personal API keys and SSO.

## Registry maintenance

- [ ] Review assignment naming in the worker access API and UI. DELETE persists a durable
  access block, and PUT explicitly grants or restores access. Clarify naming without weakening
  those semantics or removing owner-approved administrative alternatives.
- [ ] Design any narrower admission policy separately. Current connected onboarding trusts the
  enrolled worker's locally verified account assertion.

## Installer and configuration

### Workspace AWS ownership

Workspace owns local lifecycle and persistence. Feature deployment actions own the AWS resources
they explicitly require. `lza installer deploy` owns installer prerequisites; configuration
synchronization never provisions missing remotes.

#### Installer prerequisite ownership

- [ ] If retained, define its contract as preparation of shared workspace operational substrate:
  workspace-owned paths/metadata, the Workbench assets bucket, and cross-feature prerequisite
  coordination. It must not become the owner of installer source policy or configuration
  repository policy.

#### Future installer prerequisite enhancements

Installer prerequisites are reconciled from the current installer configuration in `lza-workspace.yaml`.

The future implementation should preserve the following behavior:

Connected init is a read-only adoption workflow. Decide where an explicit provisioning action
belongs for the create-or-validate requirements below before implementing them. The original
init/configuration-change trigger must not introduce AWS writes into connected init.

#### Installer source


- [ ] `RepositorySource=codecommit`
  - On init or changed configuration:
    - Create or validate the `lza-installer-source` CodeCommit repository in the management account.
  - On import:
    - Validate that the configured repository exists and is accessible.
    - Do not recreate missing imported resources automatically.

- [ ] `RepositorySource=s3`
  - On init or changed configuration:
    - Create or validate the versioned
      `s3-lza-installer-source-<account-id>-<region>` bucket.
  - On import:
    - Validate that the configured bucket exists and is accessible.
    - Do not recreate missing imported resources automatically.
  - Keep installer source packaging, upload, and S3-specific installer template synthesis under installer deployment.

#### Configuration repository


- [ ] `ConfigurationRepositoryLocation=codeconnection`
  - On init, changed configuration, and import:
    - Require `ConfigCodeConnectionArn`.
    - Require the configured repository owner, name, and branch.
    - Validate that the CodeConnections connection exists and is accessible.
    - Validate repository accessibility where possible.
    - Do not create CodeConnections or external repository resources.

- [ ] `ConfigurationRepositoryLocation=s3`
  - Treat as a separate LZA-specific configuration workflow.
  - Do not create the LZA-managed `aws-accelerator-config-<account-id>-<region>` bucket during configuration synchronization.
  - When importing an existing deployment, validate the discovered bucket and access.
  - Revisit exact configuration deployment behavior when S3 configuration deployment support is implemented.

#### Installer plan and deploy

- [ ] Report validation-only readiness for the selected installer source, including its required
  GitHub secret/repository, CodeCommit repository and branch, or S3 source object. Keep source
  provisioning and synchronization in their dedicated future workflows.
  The plan checks the GitHub secret and the CodeCommit repository and branch. GitHub repository
  access and S3 source-object checks remain open.

### `lza installer deploy`

Deploy or update the LZA installer CloudFormation stack in the management account.

Future design decision:

- [ ] Prepare and synchronize installer source code across Amazon S3, AWS CodeCommit, and the official AWS GitHub repository when the configured LZA version or source settings require it.
- [ ] Follow the AWS source-location requirements for S3 packaging and synthesized installer parameters: <https://docs.aws.amazon.com/solutions/latest/landing-zone-accelerator-on-aws/source-code-location.html>.

### `lza config edit`

Future command for safely modifying selected parts of the local LZA configuration through structured Workbench workflows.

Do not implement until configuration schemas and generation/mutation behavior are sufficiently defined.

Potential future usage:

```text
lza config edit accounts
lza config edit organization
lza config edit regions
lza config edit network
```

Future design checklist:

- [ ] Decide which LZA configuration domains can be safely mutated by Workbench.
- [ ] Define version-aware configuration models before modifying customer YAML.
- [ ] Preserve unsupported and unknown configuration content.
- [ ] Validate proposed changes before writing files.
- [ ] Show planned changes and require confirmation before mutation.
- [ ] Support `--dry-run`.
- [ ] Keep modification local; do not implicitly push or deploy configuration.
- [ ] Ensure `lza config deploy` remains the explicit synchronization and execution workflow.
- [ ] Reuse configuration-generation functionality where appropriate.

### Workspace tools

- [ ] Generate reproducible editor JSON Schema from `WorkspaceConfig`.
- [ ] Add read-only discovery and selection of existing local AWS profiles in Web workspace setup.
  Never modify the user's AWS config or credentials files. Use the selected workspace profile as
  the source identity for runtime AssumeRole access to member accounts instead of creating
  per-account profiles.
- [ ] Add on-demand discovery of official LZA releases in the Web interface. Keep CLI version input
  manual.
- [ ] When changing the configured LZA version, warn the user about relevant breaking or
  configuration changes from the official release notes and require confirmation before
  proceeding. Do not modify customer configuration automatically.
