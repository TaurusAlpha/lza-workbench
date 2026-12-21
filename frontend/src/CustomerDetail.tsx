import { Alert, Badge, Button, Drawer, Loader, Menu, TextInput } from '@mantine/core';
import { skipToken, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { CustomerWorkers } from './Workers';
import type { FormEvent } from 'react';
import type { components, operations } from './api.generated';
import { readRegistry, postRegistry, Unauthorized } from './registryApi';
import { classifyObservationStatus, Observation, ObservedChangesList, VersionSummary } from './CustomerTable';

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
    for (const name of ['customer-generations', 'generation-detail', 'generation-changes', 'generation-snapshots']) {
      void client.invalidateQueries({ queryKey: [name, customerId] });
    }
    void client.invalidateQueries({ queryKey: ['recent-changes'] });
  }, [client, customerId, job?.id, job?.status]);

  return (
    <div className="publish-control">
      <Button size="xs" variant="light" loading={enqueue.isPending} disabled={current.isPending || pending(job)}
        onClick={() => enqueue.mutate(enqueue.isError ? enqueue.variables : crypto.getRandomValues(new Uint32Array(4)).join('-'))}>
        Publish status now
      </Button>
      {job && (
        <div className="publish-status" role="status">
          <span>Publish job</span>
          <Badge size="xs" variant="light" color={pending(job) ? 'blue' : job.status === 'succeeded' ? 'gray' : 'red'}>
            {job.status}
          </Badge>
          {(job.error_code || job.error_summary) && (
            <span className="publish-error">{[job.error_code, job.error_summary].filter(Boolean).join(' · ')}</span>
          )}
        </div>
      )}
      {error && !(error instanceof Unauthorized) && (
        <div className="publish-error" role="alert">Could not {enqueue.isError ? 'request' : 'check'} publication.</div>
      )}
    </div>
  );
}

export function CustomerDetail({ customer, onUnauthorized }: {
  customer: Customer;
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
      `/api/v1/customers/${encodeURIComponent(customer.id)}/generations`, signal,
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
  async function closeGeneration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setClosing(true);
    setCloseError('');
    try {
      await postRegistry<Generation>(
        `/api/v1/customers/${encodeURIComponent(customer.id)}/generations/${encodeURIComponent(selectedGenerationId)}/close`,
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

  const showDistinctId = customer.id.toLowerCase() !== customer.display_name.trim().toLowerCase();
  const view = generationDetail?.current_view;
  const lastChecked = generationDetail?.last_received_at ?? null;
  const stackValue = view?.installer_stack.value?.status;
  const installerPipelineValue = view?.installer_pipeline.value?.status;
  const configPipelineValue = view?.configuration_pipeline.value?.status;
  const repoValue = view?.configuration_repository.value?.location ?? view?.configuration_repository.value?.type;

  return (
    <main className="dashboard">
      <div className="page-heading">
        <div className="page-heading-main">
          <h1>{customer.display_name}</h1>
          <div className="customer-subtitle" aria-label="Customer target">
            {showDistinctId && (
              <span className="customer-subtitle-item">ID <code className="identifier">{customer.id}</code></span>
            )}
            <span className="customer-subtitle-item">Account <code className="identifier">{customer.expected_management_account_id}</code></span>
            <span className="customer-subtitle-item">Region <code className="identifier">{customer.expected_home_region}</code></span>
            {view && (
              <VersionSummary
                configured={view.configured_lza_version}
                deployed={view.deployed_lza_version}
              />
            )}
          </div>
        </div>
        <PublishStatus customerId={customer.id} onUnauthorized={onUnauthorized} />
      </div>

      <CustomerWorkers customerId={customer.id} onUnauthorized={onUnauthorized} />

      {generationsQuery.isPending && <div className="notice" role="status"><Loader size="sm" /> Loading generations…</div>}
      {generationsQuery.isError && !(generationsQuery.error instanceof Unauthorized) && (
        <Alert color="red" title="Unable to load generations" role="alert" mt="md">
          {errorText(generationsQuery.error)}
          <Button variant="subtle" size="compact-sm" ml="sm" onClick={() => void generationsQuery.refetch()}>Retry</Button>
        </Alert>
      )}
      {generationsQuery.data && (
        <section className="generation-panel" aria-label="Installation status">
          <div className="generation-heading">
            <div className="generation-heading-main">
              <h2>Installation status</h2>
              {selectedGeneration ? (
                <Badge variant="light" color={selectedGeneration.status === 'ACTIVE' ? 'teal' : 'gray'}>
                  {selectedGeneration.status}
                </Badge>
              ) : !activeGeneration && (
                <p>No active installation.</p>
              )}
              {selectedGeneration && !activeGeneration && (
                <p>No active installation.</p>
              )}
            </div>
            {generationDetail && (
              <div className="generation-freshness">
                {generationDetail.last_received_at ? (
                  <>
                    <span>Last checked {utcFormat.format(new Date(generationDetail.last_received_at))} UTC</span>
                    {generationDetail.stale && <Badge size="xs" variant="light" color="orange">Stale</Badge>}
                  </>
                ) : (
                  <span>Not checked yet</span>
                )}
              </div>
            )}
          </div>

          {!generations.length ? (
            <p className="changes-empty">No generation history is available.</p>
          ) : (
            <>
              {selectedGeneration?.status === 'CLOSED' && (
                <div className="generation-meta">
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
                  {activeGeneration && (
                    <Button variant="subtle" size="compact-xs" onClick={() => setSelectedGenerationId(activeGeneration.id)}>
                      Return to active
                    </Button>
                  )}
                </div>
              )}

              {generationQuery.isPending && <div className="notice" role="status"><Loader size="sm" /> Loading generation status…</div>}
              {detailError && !(detailError instanceof Unauthorized) && (
                <Alert color="red" title="Unable to load generation history" role="alert" mt="md">
                  {errorText(detailError)}
                </Alert>
              )}
              {generationDetail && view && (
                <div className="current-status" aria-label="LZA deployment state">
                  {([
                    {
                      label: 'Installer stack',
                      observation: view.installer_stack,
                      value: stackValue,
                      tone: classifyObservationStatus(view.installer_stack, stackValue, 'stack'),
                      monospace: false,
                    },
                    {
                      label: 'Installer pipeline',
                      observation: view.installer_pipeline,
                      value: installerPipelineValue,
                      tone: classifyObservationStatus(view.installer_pipeline, installerPipelineValue, 'pipeline'),
                      monospace: false,
                    },
                    {
                      label: 'Configuration pipeline',
                      observation: view.configuration_pipeline,
                      value: configPipelineValue,
                      tone: classifyObservationStatus(view.configuration_pipeline, configPipelineValue, 'pipeline'),
                      monospace: false,
                    },
                    {
                      label: 'Repository',
                      observation: view.configuration_repository,
                      value: repoValue,
                      tone: classifyObservationStatus(view.configuration_repository, repoValue, 'repository'),
                      monospace: true,
                    },
                  ] as const).map((field) => {
                    const cardClass = field.tone === 'neutral'
                      ? 'status-field'
                      : `status-field status-field-${field.tone}`;
                    return (
                      <div className={cardClass} key={field.label}>
                        <span className="status-field-label">{field.label}</span>
                        <Observation
                          observation={field.observation}
                          value={field.value}
                          monospace={field.monospace}
                          referenceTimestamp={lastChecked}
                        />
                      </div>
                    );
                  })}
                </div>
              )}
              <div className="generation-secondary">
                <div className="generation-secondary-group">
                  <Button size="xs" variant="default" onClick={() => setChangesOpen(true)}>Observed changes</Button>
                  <Button size="xs" variant="default" onClick={() => setSnapshotsOpen(true)}>Check history</Button>
                </div>
                {generations.length > 0 && (
                  <div className="generation-secondary-group">
                    <Menu position="bottom-end" withinPortal>
                      <Menu.Target>
                        <Button variant="subtle" color="gray" size="xs" aria-label="Generation history and actions">More</Button>
                      </Menu.Target>
                      <Menu.Dropdown>
                        <Menu.Label>Installations</Menu.Label>
                        {generations.map((generation, index) => (
                          <Menu.Item
                            key={generation.id}
                            fw={generation.id === selectedGenerationId ? 600 : undefined}
                            onClick={() => setSelectedGenerationId(generation.id)}
                          >
                            {`Installation ${index + 1} · ${generation.status}`}
                            {generation.id === selectedGenerationId ? ' (viewing)' : ''}
                          </Menu.Item>
                        ))}
                        {selectedGeneration?.status === 'ACTIVE' && (
                          <>
                            <Menu.Divider />
                            <Menu.Item color="red" onClick={() => setCloseOpen(true)}>Close generation</Menu.Item>
                          </>
                        )}
                      </Menu.Dropdown>
                    </Menu>
                  </div>
                )}
              </div>
            </>
          )}
        </section>
      )}

      <Drawer opened={changesOpen} onClose={() => setChangesOpen(false)} title="Observed changes"
        position="right" size={620} closeButtonProps={{ 'aria-label': 'Close observed changes' }}>
        <h2 className="changes-drawer-heading">{customer.display_name}</h2>
        <p className="changes-note">
          Changes are detected between status checks within this installation. They appear when a new status check is published.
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

      <Drawer opened={snapshotsOpen} onClose={() => setSnapshotsOpen(false)} title="Check history"
        position="right" size={720} closeButtonProps={{ 'aria-label': 'Close check history' }}>
        <h2 className="changes-drawer-heading">{customer.display_name}</h2>
        {snapshotsQuery.isPending && <div className="notice" role="status"><Loader size="sm" /> Loading check history…</div>}
        {snapshots && !snapshots.length && <p className="changes-empty">No status checks recorded in this installation.</p>}
        {snapshots?.map((snapshot) => (
          <article className="snapshot-entry" key={snapshot.id}>
            <div className="change-heading">
              <strong>Check #{snapshot.id}</strong>
              <time dateTime={snapshot.received_at}>{utcFormat.format(new Date(snapshot.received_at))} UTC</time>
            </div>
            <pre>{JSON.stringify(snapshot.payload, null, 2)}</pre>
          </article>
        ))}
      </Drawer>

      <Drawer opened={closeOpen} onClose={() => setCloseOpen(false)} title="Close active generation"
        position="right" size={460}>
        <form onSubmit={closeGeneration}>
          <p className="changes-note">Closing a generation retains its check and observed change history. The next eligible live publication can open its successor.</p>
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
