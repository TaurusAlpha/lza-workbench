"""Poll for typed publication jobs and renew leases during read-only collection."""

import logging
import random
import signal
from concurrent.futures import ThreadPoolExecutor, wait
from threading import Event
from time import monotonic, sleep
from typing import Literal

import httpx2
from pydantic import AwareDatetime, BaseModel, Field, SecretStr, ValidationError

from lza_workbench import __version__
from lza_workbench.errors import LzaError
from lza_workbench.interfaces.agent import publication
from lza_workbench.interfaces.worker.config import CustomerId, JobType, WorkerConfig, load_config
from lza_workbench.workspace.context import WorkspaceContext, load_workspace_context
from lza_workbench.workspace.persistence import load_workspace_config

logger = logging.getLogger(__name__)
HEARTBEAT = 20
LEASE = 60


class Assignment(BaseModel, extra="forbid", strict=True):
    job_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    customer_id: CustomerId
    job_type: JobType
    job_class: Literal["read_only"]
    job_schema_version: Literal[1]
    lease_token: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$")
    lease_expires_at: AwareDatetime
    expected_management_account_id: str = Field(pattern=r"^[0-9]{12}$")
    expected_home_region: str
    expected_installer_stack_name: str


def bound_workspace(config: WorkerConfig, job: Assignment) -> WorkspaceContext:
    if not config.enabled(job.customer_id):
        raise LzaError("Customer not enabled.")
    binding = config.customers[job.customer_id]
    workspace = load_workspace_context(binding.workspace_dir, include_state=False)
    link = workspace.config.registry
    target = workspace.environment_target
    if (
        workspace.workspace_dir != binding.workspace_dir
        or link is None
        or link.customer_id != job.customer_id
        or str(link.url) != str(config.registry_url)
        or target.installer_stack_name != job.expected_installer_stack_name
    ):
        raise LzaError("Workspace binding mismatch.")
    if (
        target.account_id != job.expected_management_account_id
        or target.region != job.expected_home_region
    ):
        raise publication.AwsContextMismatch("AWS target mismatch.")
    aws = workspace.config.aws
    aws.profile = binding.aws_profile or aws.profile
    aws.role_arn = binding.role_arn or aws.role_arn
    return workspace


class LeaseLost(Exception):
    pass


def execute(client: httpx2.Client, config: WorkerConfig, token: SecretStr, job: Assignment) -> None:
    path = f"{job.job_id}/"
    deadline = monotonic() + LEASE

    def report(action: str, **fields: str) -> None:
        nonlocal deadline
        while monotonic() < deadline:
            started = monotonic()
            try:
                response = client.post(
                    path + action, json={"lease_token": job.lease_token, **fields}
                )
                if response.status_code == 200:
                    deadline = started + LEASE
                    if monotonic() >= deadline:
                        raise LeaseLost
                    return
                if response.status_code < 500:
                    raise LeaseLost
            except httpx2.RequestError:
                pass
            logger.warning("Registry unavailable during job reporting. Retrying.")
            sleep(3)
        raise LeaseLost

    report("heartbeat")
    failure = "INVALID_BINDING"
    try:
        workspace = bound_workspace(config, job)
        failure = "PUBLICATION_FAILED"
        with ThreadPoolExecutor(max_workers=1) as pool:
            collection = pool.submit(publication.collect_snapshot, workspace)
            while not wait([collection], timeout=HEARTBEAT).done:
                report("heartbeat")
            snapshot = collection.result()
            # Require a fresh lease immediately before the independent snapshot request.
            report("heartbeat")
            url = f"{str(config.registry_url).rstrip('/')}/api/v1/worker/jobs/{job.job_id}/snapshot"
            sending = pool.submit(
                publication.send_worker_snapshot, url, snapshot, token, job.lease_token
            )
            while not wait([sending], timeout=HEARTBEAT).done:
                report("heartbeat")
            sending.result()
    except LeaseLost:
        raise
    except publication.AwsContextMismatch:
        report("complete", status="failed", error_code="AWS_CONTEXT_MISMATCH")
    except Exception:
        # Never forward exception messages, workspace paths, or provider diagnostics.
        report("complete", status="failed", error_code=failure)
    else:
        report("complete", status="succeeded")


def ready_customers(config: WorkerConfig) -> list[str]:
    """Report readable local links with publication enabled, without contacting AWS."""
    ready = []
    for customer_id, binding in config.customers.items():
        if not config.enabled(customer_id):
            continue
        try:
            workspace = load_workspace_config(binding.workspace_dir)
        except (LzaError, OSError):
            continue
        link = workspace.registry
        if (
            link
            and link.customer_id == customer_id
            and str(link.url) == str(config.registry_url)
            and workspace.aws.account_id
        ):
            ready.append(customer_id)
    return sorted(ready)


def poll(client: httpx2.Client, config: WorkerConfig, token: SecretStr, stop: Event) -> None:
    claim = {
        "protocol_version": 1,
        "workbench_version": __version__,
        "local_customer_ids": sorted(config.customers),
        "supported_job_types": {"status.publish": 1},
    }

    while not stop.is_set():
        try:
            response = client.post(
                "claim", json={**claim, "publish_customer_ids": ready_customers(config)}
            )
            if response.status_code in (401, 403):
                raise LzaError(
                    "Registry denied worker access. Check enrollment with the registry administrator."
                )
            response.raise_for_status()
            if response.content.strip() != b"null":
                job = Assignment.model_validate_json(response.content)
                execute(client, config, token, job)
                continue
        except LeaseLost:
            logger.warning("Could not confirm worker lease or completion. Stopped processing job.")
        except (httpx2.HTTPError, ValidationError):
            logger.warning("Worker poll failed or returned an invalid assignment. Retrying.")
        stop.wait(random.uniform(3, 5))


def run_worker() -> None:
    config = load_config()
    token = config.credential
    if config.worker_id is None or token is None:
        raise LzaError("Run lza worker register before starting the worker.")
    secret = token.get_secret_value()
    if not secret.isascii() or any(not c.isprintable() or c.isspace() for c in secret):
        raise LzaError("Invalid registry token.")
    stop = Event()
    previous = {
        sig: signal.signal(sig, lambda *_: stop.set()) for sig in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        with httpx2.Client(
            trust_env=config.registry_url.scheme == "https",
            base_url=f"{str(config.registry_url).rstrip('/')}/api/v1/worker/jobs/",
            headers={"Authorization": f"Bearer {secret}"},
            verify=True,
            follow_redirects=False,
            timeout=httpx2.Timeout(10, connect=5),
        ) as client:
            poll(client, config, token, stop)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
