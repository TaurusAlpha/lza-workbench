# Phase 0 manual acceptance

The owner confirmed login, logout and worker enrollment. Automated checks cover bootstrap and
session persistence across restart, CSRF, credential separation, rate limiting, revocation,
expired-session replay and onboarding through publication on disposable PostgreSQL with mocked
AWS reads. These checks do not close the outstanding browser, deployed Registry or live AWS
scenarios below. Record evidence without secrets.

Use a fresh disposable Registry database with the current backend and frontend behind a trusted
HTTPS endpoint. Loopback HTTP works for a same-machine development check. Keep the
acceptance Registry's records for evidence. Keep production databases, customer AWS resources,
repository branches and existing workspace files untouched.

Use two engineers with independently enrolled workers, local AWS profiles that resolve to the
same test management account, and separate new workspace directories. For each deployed
repository type under acceptance, use an installer and a test repository or bucket with complete
LZA configuration. Run `make bootstrap-admin` from the repository root against the isolated
Registry after startup. Sign in with the administrator username/password. Keep passwords and
worker enrollment tokens out of shell history and evidence.

## 1. Onboard both engineers

In the browser, open **Workers → Add worker** twice. Hand each engineer their own 15-minute,
single-use token. Run from the Workbench checkout. Replace the example URL, profile and region.

**Machine A**

```sh
registry_url=https://registry.example.com
region=eu-west-1
profile=engineer-a
workspace="$HOME/lza-acceptance-a"
aws sso login --profile "$profile"
uv run --project workbench lza worker register --registry-url "$registry_url"
uv run --project workbench lza init "Acceptance A" --connected \
  --aws-profile "$profile" --aws-region "$region" --workspace-dir "$workspace"
uv run --project workbench lza worker run
```

**Machine B**

```sh
registry_url=https://registry.example.com
region=eu-west-1
profile=engineer-b
workspace="$HOME/lza-acceptance-b"
aws sso login --profile "$profile"
uv run --project workbench lza worker register --registry-url "$registry_url"
uv run --project workbench lza init "Acceptance B" --connected \
  --aws-profile "$profile" --aws-region "$region" --workspace-dir "$workspace"
uv run --project workbench lza worker run
```

Use the local authentication method if it differs from SSO. Add `--installer-stack-name` for a
custom stack name. For CodeConnection, add `--config-repository-url` with the discovered
owner/repository's credential-free HTTPS or SSH clone URL and authenticate to Git externally.
For CodeCommit use an AWS profile that resolves directly to the management account, including
any role assumption in the profile.

Check that **Customers** lists one customer for the management account, both workers appear
under **Connected workers**, and both report an eligible binding without administrative setup
of customer access. Each workspace should have an imported installer template, a complete local
configuration and a sync baseline. Verify any installer settings reported as unavailable before
using the workspace for an unrelated deployment. Repeat with a pre-existing Registry customer
if the first run created one. For standalone isolation, use a new disposable destination and
`lza init "Standalone acceptance" --workspace-dir <new-path> --skip-aws-check` without
`--connected`. Check that there is no Registry link.

## 2. Verify status publication and leases

Use only one polling worker for cases targeting a particular machine. Stop the other worker
with Ctrl+C first. Record job IDs, timestamps, outcome codes and snapshot counts. A successful
upload can add a snapshot even if completion is later interrupted.

| Scenario | Action and expected result |
| --- | --- |
| Happy path | Select **Publish status now** while a worker is online and locally ready. The job reaches `succeeded`, one snapshot is added, and customer observations refresh with the new intake. Intermediate states can be brief. |
| Deferred worker | Stop both workers. After presence expires, enqueue once. The job stays queued. Start one worker and confirm the same job completes and adds one snapshot. |
| AWS mismatch | With a stopped test worker, save its binding privately and set a per-customer `aws_profile` for an authenticated wrong-account test context. Use a test workspace without a role override that could redirect STS to the correct account. Start the worker and enqueue. Expect `AWS_CONTEXT_MISMATCH` and no new snapshot. Restore the binding and restart. |
| Lease expiry | With one worker, enqueue and force-stop that specific acceptance process during `claimed` or `running`. Ctrl+C and SIGTERM drain instead. After 60 seconds from the last renewal, trigger a job detail read or use browser polling. Expect `interrupted` with `LEASE_EXPIRED`. If the job finished before the stop, repeat and capture a running attempt. Restarting the worker must leave the old job interrupted. |
| Unsupported job | Use a private API client with the administrator session cookie and `X-Registry-CSRF: 1`. POST `{"job_type":"unsupported.acceptance","idempotency_key":"unsupported-acceptance"}` to `/api/v1/customers/{customer_id}/jobs`. Expect HTTP 422 and no new job. |
| Workspace integrity | Before requesting a successful publication, record SHA-256 checksums and modification times for the polling worker's `.lza/state.json` and `AWSAccelerator-InstallerStack.template`. Compare both values afterward. Both files remain unchanged. Use the installer path recorded in workspace metadata. |

## 3. Verify presence, access and failure recovery

- With a worker stopped, block its access to the test customer from **Workers**. Restart it and
  confirm it cannot claim that customer's queued jobs. Try connected init against a **different
  unused local destination** with that same worker. It must fail at the access check, preserve the
  block and leave the destination absent. Restore access explicitly in the UI.
- Revoke one enrolled worker and confirm its old credential is refused. An active lease for that
  worker becomes interrupted. Issue a new enrollment token, register the same worker again and
  confirm it retains its identity and access policy. Reuse of a redeemed token must fail. Allow an
  unused token to expire and check that it fails as well.
- Use controlled test contexts lacking required discovery or configuration-read permissions.
  Verify failures leave the destination absent and do not publish an eligible binding. Repeat
  with an existing local destination and confirm its files are unchanged. For the target mismatch
  case, use a disposable Registry with conflicting target metadata for the test account.
- If installation failed after Registry finalization, retry against the same account after
  resolving the local failure. If installation succeeded but binding failed, complete it with
  `lza worker bind --workspace-dir <workspace>` and restart the worker. Confirm readiness only
  once the worker reports its local binding.

## 4. Accept the frontend shell

Open `/#/customers/{customer_id}` before sign-in, sign in, navigate to `/#/workers`, and use
browser Back and Forward. Test an invalid customer link. In both themes, check sidebar search,
resize and collapse, customer selection, access management and queued/success/failure display.
Check lifecycle via the authenticated Registry API on disposable records and verify history in the UI. The customer card has no generation lifecycle controls. Check session behavior on reload or expired
administrator session. Verify reload preserves the session, logout revokes it, and expired sessions
return to sign-in without changing the hash destination. The customer tab routes and active Overview belong to Increment 1.2.

Stop test workers, restore any temporary local binding edits and clear browser authentication.
Retain evidence in the isolated environment. Mark the applicable items in [TODO.md](../TODO.md)
only when the corresponding scenarios have been verified.


## 5. Accept Web authentication

1. On a fresh isolated Registry, run `make up` and `make bootstrap-admin`. Confirm a second bootstrap
   refuses to replace the account. Restart the Registry and sign in with the original credentials.
2. Open a customer deep link in a private browser window. Confirm protected data is unavailable
   before sign-in. Use a wrong username and a wrong password separately and confirm the same error.
   In an isolated run, eight failures block subsequent sign-in until the 15-minute window expires.
3. Sign in and reload the deep link. Confirm the application remains signed in. Inspect cookie
   attributes without copying its value. Expect Secure, HttpOnly and SameSite=Strict.
4. Open the Registry in two tabs. Sign out from one and refresh the other. Confirm it returns to
   sign-in and retains the requested route. Confirm normal expiration also returns to sign-in.
5. Enroll a test worker through the UI and complete a publication job. Confirm its credential
   cannot access an administrative endpoint. The automated suite covers CSRF rejection and replay
   of revoked or expired sessions.

Apply these checks only to the isolated environment. Record outcomes without passwords or cookies.
