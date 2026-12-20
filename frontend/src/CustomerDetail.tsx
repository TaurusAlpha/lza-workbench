import { Alert, Button, Drawer, Loader } from '@mantine/core';
import { skipToken, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { CustomerWorkers } from './Workers';
import type { components } from './api.generated';
import { readRegistry, postRegistry, Unauthorized } from './registryApi';

type Customer = components['schemas']['CustomerResponse'];
type Generation = components['schemas']['GenerationResponse'];
type SnapshotHistory = components['schemas']['SnapshotHistoryResponse'];

const registryQueryOptions = { retry: false, refetchOnWindowFocus: false } as const;
const utcFormat = new Intl.DateTimeFormat('en', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC',
});

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : 'Registry request failed.';
}

type Job = components['schemas']['JobView'];

function pending(job?: Job | null) {
  return !!job && ['queued', 'claimed', 'running'].includes(job.status);
}

function PublishStatus({ customerId, onUnauthorized }: {
  customerId: string;
  onUnauthorized: () => void;
}) {
  const client = useQueryClient();
  const key = ['publication', customerId];
  const url = `/api/v1/customers/${encodeURIComponent(customerId)}/jobs`;
  const current = useQuery({
    ...registryQueryOptions,
    queryKey: key,
    queryFn: async ({ signal }) => {
      const job = client.getQueryData<Job | null>(key);
      if (job && pending(job)) {
        return readRegistry<Job>(`/api/v1/jobs/${job.id}`, signal);
      }
      const jobs = await readRegistry<Job[]>(url, signal);
      return jobs.find(pending) ?? jobs[0] ?? null;
    },
    refetchInterval: (query) => pending(query.state.data) ? 3000 : false,
  });
  const enqueue = useMutation({
    mutationFn: (idempotency_key: string) => postRegistry<Job>(url, {
      job_type: 'status.publish', idempotency_key,
    }),
    onSuccess: async (job) => {
      await client.cancelQueries({ queryKey: key });
      client.setQueryData(key, job);
    },
  });
  const job = current.data;
  const error = current.error ?? enqueue.error;
  useEffect(() => {
    if (error instanceof Unauthorized) onUnauthorized();
  }, [error, onUnauthorized]);
  useEffect(() => {
    if (job?.status !== 'succeeded') return;
    for (const name of ['customer-generations', 'generation-snapshots']) {
      void client.invalidateQueries({ queryKey: [name, customerId] });
    }
    void client.invalidateQueries({ queryKey: ['recent-changes'] });
  }, [client, customerId, job?.id, job?.status]);

  return (
    <div>
      <Button size="xs" loading={enqueue.isPending} disabled={current.isPending || pending(job)}
        onClick={() => enqueue.mutate(enqueue.isError ? enqueue.variables : crypto.getRandomValues(new Uint32Array(4)).join('-'))}>
        Publish status now
      </Button>
      {job && <div role="status">{job.status} {job.error_code} {job.error_summary}</div>}
      {error && !(error instanceof Unauthorized) && (
        <div role="alert">Could not {enqueue.isError ? 'request' : 'check'} publication.</div>
      )}
    </div>
  );
}

export function CustomerDetail({ customer, onBack, onUnauthorized }: {
  customer: Customer;
  onBack: () => void;
  onUnauthorized: () => void;
}) {
  const [snapshotsOpen, setSnapshotsOpen] = useState(false);

  const generationsQuery = useQuery({
    ...registryQueryOptions,
    enabled: snapshotsOpen,
    queryKey: ['customer-generations', customer.id],
    queryFn: ({ signal }) => readRegistry<Generation[]>(
      `/api/v1/customers/${encodeURIComponent(customer.id)}/generations`, signal,
    ),
  });
  const generations = generationsQuery.data ?? [];
  const generationId = (generations.find((generation) => generation.status === 'ACTIVE')
    ?? generations[generations.length - 1])?.id;
  const snapshotsQuery = useQuery({
    ...registryQueryOptions,
    queryKey: ['generation-snapshots', customer.id, generationId],
    queryFn: snapshotsOpen && generationId
      ? ({ signal }) => readRegistry<SnapshotHistory[]>(
        `/api/v1/customers/${encodeURIComponent(customer.id)}/generations/${encodeURIComponent(generationId)}/snapshots`,
        signal,
      )
      : skipToken,
  });

  const historyError = generationsQuery.error ?? snapshotsQuery.error;
  const unauthorized = generationsQuery.error instanceof Unauthorized || snapshotsQuery.error instanceof Unauthorized;
  useEffect(() => {
    if (unauthorized) onUnauthorized();
  }, [onUnauthorized, unauthorized]);
  const snapshots = snapshotsQuery.data;

  return (
    <main className="dashboard">
      <div className="page-heading">
        <div>
          <Button variant="subtle" size="compact-sm" onClick={onBack}>← Customers</Button>
          <h1>{customer.display_name}</h1>
          <p className="identifier">{customer.id}</p>
        </div>
        <PublishStatus customerId={customer.id} onUnauthorized={onUnauthorized} />
      </div>

      <section className="table-panel customer-target" aria-label="Customer target">
        <div><span className="secondary">Management account</span><strong className="identifier">{customer.expected_management_account_id}</strong></div>
        <div><span className="secondary">Home region</span><strong className="identifier">{customer.expected_home_region}</strong></div>
        <div><span className="secondary">Installer stack</span><strong className="identifier">{customer.expected_installer_stack_name}</strong></div>
      </section>

      <CustomerWorkers customerId={customer.id} onUnauthorized={onUnauthorized} />

      <Button variant="default" mt="md" onClick={() => setSnapshotsOpen(true)}>Snapshot history</Button>

      <Drawer opened={snapshotsOpen} onClose={() => setSnapshotsOpen(false)} title="Snapshot history"
        position="right" size={720} closeButtonProps={{ 'aria-label': 'Close snapshot history' }}>
        <h2 className="changes-drawer-heading">{customer.display_name}</h2>
        {historyError && !(historyError instanceof Unauthorized) ? (
          <Alert color="red" title="Unable to load snapshot history" role="alert" mt="md">
            {errorText(historyError)}
            <Button variant="subtle" size="compact-sm" ml="sm"
              onClick={() => void (generationsQuery.isError ? generationsQuery.refetch() : snapshotsQuery.refetch())}>
              Retry
            </Button>
          </Alert>
        ) : generationsQuery.isPending || (generationId && snapshotsQuery.isPending) ? (
          <div className="notice" role="status"><Loader size="sm" /> Loading snapshots…</div>
        ) : (!generationId || snapshots?.length === 0) && (
          <p className="changes-empty">No snapshots available.</p>
        )}
        {snapshots?.map((snapshot) => (
          <article className="snapshot-entry" key={snapshot.id}>
            <div className="change-heading">
              <strong>Snapshot {snapshot.id}</strong>
              <time dateTime={snapshot.received_at}>{utcFormat.format(new Date(snapshot.received_at))} UTC</time>
            </div>
            <pre>{JSON.stringify(snapshot.payload, null, 2)}</pre>
          </article>
        ))}
      </Drawer>
    </main>
  );
}
