import { Alert, Badge, Button, Drawer, Loader, NativeSelect, TextInput } from '@mantine/core';
import { skipToken, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { CustomerWorkers } from './Workers';
import type { FormEvent } from 'react';
import type { components, operations } from './api.generated';
import { readRegistry, postRegistry, Unauthorized } from './registryApi';
import { Observation, ObservedChangesList, Versions } from './CustomerTable';

type Customer = components['schemas']['CustomerResponse'];
type Generation = components['schemas']['GenerationResponse'];
type GenerationDetailResponse = operations['getGeneration']['responses'][200]['content']['application/json'];
type ChangesPage = operations['listGenerationChanges']['responses'][200]['content']['application/json'];
type SnapshotHistory = components['schemas']['SnapshotHistoryResponse'];

const registryQueryOptions = { retry: false, refetchOnWindowFocus: false } as const;
const CHANGE_PAGE_SIZE = 50;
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

function PublishStatus({ customerId, token, onUnauthorized }: {
  customerId: string;
  token: string;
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
        return readRegistry<Job>(`/api/v1/jobs/${job.id}`, token, signal);
      }
      const jobs = await readRegistry<Job[]>(url, token, signal);
      return jobs.find(pending) ?? jobs[0] ?? null;
    },
    refetchInterval: (query) => pending(query.state.data) ? 3000 : false,
  });
  const enqueue = useMutation({
    mutationFn: (idempotency_key: string) => postRegistry<Job>(url, token, {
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
    for (const name of ['customer-generations', 'generation-detail', 'generation-changes', 'generation-snapshots']) {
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

export function CustomerDetail({ customer, token, onBack, onUnauthorized }: {
  customer: Customer;
  token: string;
  onBack: () => void;
  onUnauthorized: () => void;
}) {
  const queryClient = useQueryClient();
  const [selectedGenerationId, setSelectedGenerationId] = useState('');
  const [changeOffset, setChangeOffset] = useState(0);
  const [changesOpen, setChangesOpen] = useState(false);
  const [snapshotsOpen, setSnapshotsOpen] = useState(false);
  const [closeOpen, setCloseOpen] = useState(false);
  const [closeReason, setCloseReason] = useState('');
  const [closeError, setCloseError] = useState('');
  const [closing, setClosing] = useState(false);

  const generationsQuery = useQuery({
    ...registryQueryOptions,
    queryKey: ['customer-generations', customer.id],
    queryFn: ({ signal }) => readRegistry<Generation[]>(
      `/api/v1/customers/${encodeURIComponent(customer.id)}/generations`, token, signal,
    ),
  });
  const generations = generationsQuery.data ?? [];
  const activeGeneration = generations.find((generation) => generation.status === 'ACTIVE');
  useEffect(() => {
    if (generations.length && !generations.some((generation) => generation.id === selectedGenerationId)) {
      setSelectedGenerationId(activeGeneration?.id ?? generations[generations.length - 1].id);
    }
  }, [activeGeneration?.id, generations, selectedGenerationId]);
  useEffect(() => setChangeOffset(0), [selectedGenerationId]);

  const generationQuery = useQuery({
    ...registryQueryOptions,
    queryKey: ['generation-detail', customer.id, selectedGenerationId],
    queryFn: selectedGenerationId
      ? ({ signal }) => readRegistry<GenerationDetailResponse>(
        `/api/v1/customers/${encodeURIComponent(customer.id)}/generations/${encodeURIComponent(selectedGenerationId)}`,
        token,
        signal,
      )
      : skipToken,
  });
  const changesQuery = useQuery({
    ...registryQueryOptions,
    queryKey: ['generation-changes', customer.id, selectedGenerationId, changeOffset],
    queryFn: selectedGenerationId
      ? ({ signal }) => {
        const params = new URLSearchParams({
          limit: String(CHANGE_PAGE_SIZE),
          offset: String(changeOffset),
        });
        return readRegistry<ChangesPage>(
          `/api/v1/customers/${encodeURIComponent(customer.id)}/generations/${encodeURIComponent(selectedGenerationId)}/changes?${params}`,
          token,
          signal,
        );
      }
      : skipToken,
  });
  const snapshotsQuery = useQuery({
    ...registryQueryOptions,
    queryKey: ['generation-snapshots', customer.id, selectedGenerationId],
    queryFn: selectedGenerationId
      ? ({ signal }) => readRegistry<SnapshotHistory[]>(
        `/api/v1/customers/${encodeURIComponent(customer.id)}/generations/${encodeURIComponent(selectedGenerationId)}/snapshots`,
        token,
        signal,
      )
      : skipToken,
  });

  const unauthorized = [
    generationsQuery.error,
    generationQuery.error,
    changesQuery.error,
    snapshotsQuery.error,
  ].some((error) => error instanceof Unauthorized);
  useEffect(() => {
    if (unauthorized) onUnauthorized();
  }, [onUnauthorized, unauthorized]);
  useEffect(() => {
    const timer = window.setInterval(() => {
      void queryClient.refetchQueries({ type: 'active' }, { cancelRefetch: false });
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [queryClient]);

  async function closeGeneration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setClosing(true);
    setCloseError('');
    try {
      await postRegistry<Generation>(
        `/api/v1/customers/${encodeURIComponent(customer.id)}/generations/${encodeURIComponent(selectedGenerationId)}/close`,
        token,
        { reason: closeReason.trim() },
      );
      await queryClient.invalidateQueries({ queryKey: ['customer-generations', customer.id] });
      setCloseOpen(false);
      setCloseReason('');
    } catch (error) {
      if (error instanceof Unauthorized) {
        onUnauthorized();
      } else {
        setCloseError(errorText(error));
      }
    } finally {
      setClosing(false);
    }
  }

  const generationDetail = generationQuery.data;
  const changes = changesQuery.data;
  const snapshots = snapshotsQuery.data;
  const selectedGeneration = generations.find((generation) => generation.id === selectedGenerationId);
  const detailError = generationQuery.error ?? changesQuery.error ?? snapshotsQuery.error;

  return (
    <main className="dashboard">
      <div className="page-heading">
        <div>
          <Button variant="subtle" size="compact-sm" onClick={onBack}>← Customers</Button>
          <h1>{customer.display_name}</h1>
          <p className="identifier">{customer.id}</p>
        </div>
        <PublishStatus customerId={customer.id} token={token} onUnauthorized={onUnauthorized} />
      </div>

      <section className="table-panel customer-target" aria-label="Customer target">
        <div><span className="secondary">Management account</span><strong className="identifier">{customer.expected_management_account_id}</strong></div>
        <div><span className="secondary">Home region</span><strong className="identifier">{customer.expected_home_region}</strong></div>
        <div><span className="secondary">Installer stack</span><strong className="identifier">{customer.expected_installer_stack_name}</strong></div>
      </section>

      <CustomerWorkers customerId={customer.id} token={token} onUnauthorized={onUnauthorized} />

      {generationsQuery.isPending && <div className="notice" role="status"><Loader size="sm" /> Loading generations…</div>}
      {generationsQuery.isError && !(generationsQuery.error instanceof Unauthorized) && (
        <Alert color="red" title="Unable to load generations" role="alert" mt="md">
          {errorText(generationsQuery.error)}
          <Button variant="subtle" size="compact-sm" ml="sm" onClick={() => void generationsQuery.refetch()}>Retry</Button>
        </Alert>
      )}
      {generationsQuery.data && (
        <section className="generation-panel" aria-label="Generation history">
          <div className="generation-heading">
            <div>
              <h2>Installation generations</h2>
              {activeGeneration ? (
                <p>
                  Active generation <code>{activeGeneration.id}</code>
                  {' '}<Badge variant="light" color="teal">ACTIVE</Badge>
                </p>
              ) : (
                <p>No active generation. A new generation opens when an eligible live installer stack is observed.</p>
              )}
            </div>
            {generations.length > 0 && (
              <NativeSelect
                aria-label="Generation history"
                value={selectedGenerationId}
                onChange={(event) => setSelectedGenerationId(event.currentTarget.value)}
                data={generations.map((generation) => ({
                  value: generation.id,
                  label: `${generation.id} · ${generation.status}`,
                }))}
              />
            )}
          </div>

          {!generations.length ? (
            <p className="changes-empty">No generation history is available.</p>
          ) : (
            <>
              {selectedGeneration && (
                <div className="generation-meta">
                  <div><span className="secondary">Selected generation</span><code>{selectedGeneration.id}</code></div>
                  <div><span className="secondary">Status</span>
                    <Badge variant="light" color={selectedGeneration.status === 'ACTIVE' ? 'teal' : 'gray'}>
                      {selectedGeneration.status}
                    </Badge>
                  </div>
                  {selectedGeneration.closed_at && (
                    <div><span className="secondary">Closed</span>
                      <time dateTime={selectedGeneration.closed_at}>
                        {utcFormat.format(new Date(selectedGeneration.closed_at))} UTC
                      </time>
                    </div>
                  )}
                  {selectedGeneration.closed_reason && (
                    <div><span className="secondary">Closure reason</span><span>{selectedGeneration.closed_reason}</span></div>
                  )}
                </div>
              )}

              {generationQuery.isPending && <div className="notice" role="status"><Loader size="sm" /> Loading generation status…</div>}
              {detailError && !(detailError instanceof Unauthorized) && (
                <Alert color="red" title="Unable to load generation history" role="alert" mt="md">
                  {errorText(detailError)}
                </Alert>
              )}
              {generationDetail && (
                <>
                  <div className="current-status" aria-label="Current generation status">
                    <Versions
                      configured={generationDetail.current_view.configured_lza_version}
                      deployed={generationDetail.current_view.deployed_lza_version}
                    />
                    <Observation
                      observation={generationDetail.current_view.installer_stack}
                      value={generationDetail.current_view.installer_stack.value?.status}
                    />
                    <Observation
                      observation={generationDetail.current_view.configuration_repository}
                      value={generationDetail.current_view.configuration_repository.value?.location
                        ?? generationDetail.current_view.configuration_repository.value?.type}
                    />
                    <Observation
                      observation={generationDetail.current_view.installer_pipeline}
                      value={generationDetail.current_view.installer_pipeline.value?.status}
                    />
                    <Observation
                      observation={generationDetail.current_view.configuration_pipeline}
                      value={generationDetail.current_view.configuration_pipeline.value?.status}
                    />
                  </div>
                  <div className="generation-actions">
                    <Button variant="default" onClick={() => setChangesOpen(true)}>Observed Changes</Button>
                    <Button variant="default" onClick={() => setSnapshotsOpen(true)}>Snapshot history</Button>
                    {selectedGeneration?.status === 'ACTIVE' && (
                      <Button color="red" variant="light" onClick={() => setCloseOpen(true)}>Close generation</Button>
                    )}
                  </div>
                  {generationDetail.last_received_at && (
                    <p className="secondary">
                      Last snapshot received {utcFormat.format(new Date(generationDetail.last_received_at))} UTC
                      {generationDetail.stale ? ' · stale' : ''}
                    </p>
                  )}
                </>
              )}
            </>
          )}
        </section>
      )}

      <Drawer opened={changesOpen} onClose={() => setChangesOpen(false)} title="Observed changes"
        position="right" size={620} closeButtonProps={{ 'aria-label': 'Close observed changes' }}>
        <h2 className="changes-drawer-heading">{customer.display_name} · {selectedGenerationId}</h2>
        <p className="changes-note">
          Changes are detected from snapshots within this generation. They appear when a new snapshot is published.
        </p>
        {changesQuery.isPending && <div className="notice" role="status"><Loader size="sm" /> Loading observed changes…</div>}
        {changes && <ObservedChangesList changes={changes.items} />}
        {changes && changes.total > 0 && (
          <div className="changes-pagination">
            <span>{changeOffset + 1}–{changeOffset + changes.items.length} of {changes.total} changes</span>
            <div>
              <Button variant="default" size="compact-sm" disabled={changeOffset === 0}
                onClick={() => setChangeOffset(changeOffset - CHANGE_PAGE_SIZE)}>Previous</Button>
              <Button variant="default" size="compact-sm" disabled={changeOffset + CHANGE_PAGE_SIZE >= changes.total}
                onClick={() => setChangeOffset(changeOffset + CHANGE_PAGE_SIZE)}>Next</Button>
            </div>
          </div>
        )}
      </Drawer>

      <Drawer opened={snapshotsOpen} onClose={() => setSnapshotsOpen(false)} title="Snapshot history"
        position="right" size={720} closeButtonProps={{ 'aria-label': 'Close snapshot history' }}>
        <h2 className="changes-drawer-heading">{customer.display_name} · {selectedGenerationId}</h2>
        {snapshotsQuery.isPending && <div className="notice" role="status"><Loader size="sm" /> Loading snapshots…</div>}
        {snapshots && !snapshots.length && <p className="changes-empty">No snapshots in this generation.</p>}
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

      <Drawer opened={closeOpen} onClose={() => setCloseOpen(false)} title="Close active generation"
        position="right" size={460}>
        <form onSubmit={closeGeneration}>
          <p className="changes-note">Closing a generation retains its snapshot and change history. The next eligible live publication can open its successor.</p>
          <TextInput label="Reason" name="reason" required value={closeReason}
            onChange={(event) => setCloseReason(event.currentTarget.value)} />
          {closeError && <Alert color="red" title="Unable to close generation" role="alert" mt="md">{closeError}</Alert>}
          <Button type="submit" color="red" mt="md" loading={closing} disabled={!closeReason.trim()}>
            Close generation
          </Button>
        </form>
      </Drawer>
    </main>
  );
}
