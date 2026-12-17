import { Alert, Badge, Button, Code, Group, Select, Stack, Table, Text, TextInput } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import type { components } from './api.generated';
import { postRegistry, readRegistry, Unauthorized } from './registryApi';

type Worker = components['schemas']['WorkerView'];
type Customer = components['schemas']['CustomerResponse'];
type Enrollment = components['schemas']['Enrollment'];
type Props = { token: string; onUnauthorized: () => void };

function availability(worker: Worker) {
  if (worker.state === 'revoked') return 'Revoked';
  if (worker.state === 'pending') return 'Awaiting enrollment';
  return worker.online ? 'Online' : 'Offline';
}

function useWorkers(token: string, customerId?: string) {
  const filter = customerId ? `?customer_id=${encodeURIComponent(customerId)}` : '';
  return useQuery({
    queryKey: ['workers', customerId],
    queryFn: ({ signal }) => readRegistry<Worker[]>(`/api/v1/workers${filter}`, token, signal),
    refetchInterval: 5000,
    retry: false,
  });
}

export function CustomerWorkers({ customerId, token, onUnauthorized }: Props & { customerId: string }) {
  const query = useWorkers(token, customerId);
  useEffect(() => {
    if (query.error instanceof Unauthorized) onUnauthorized();
  }, [query.error, onUnauthorized]);
  const workers = query.data ?? [];
  const ready = workers.filter((worker) => worker.state === 'registered'
    && worker.ready_customer_ids.includes(customerId));
  return (
    <section className="table-panel" aria-label="Connected workers">
      <Stack gap="xs" p="sm">
        <Text fw={600}>Connected workers</Text>
        {query.isError ? <Text>Worker availability could not be loaded.</Text> : query.isPending ? (
          <Text>Loading workers…</Text>
        ) : (
          <>
            {!workers.length ? <Text>No workers connected.</Text> : workers.map((worker) => (
              <Group key={worker.id} gap="xs">
                <Text>{worker.display_name}</Text>
                <Badge variant="light">{availability(worker)}</Badge>
                <Text size="sm">{worker.ready_customer_ids.includes(customerId)
                  ? 'Local binding reported' : 'No eligible binding reported'}</Text>
              </Group>
            ))}
            {ready.length === 0 ? <Text size="sm">No eligible local binding reported. Publication requests can still queue.</Text>
              : !ready.some((worker) => worker.online) && <Text size="sm">Workers with eligible bindings are offline. Publication requests can still queue.</Text>}
          </>
        )}
      </Stack>
    </section>
  );
}

export function Workers({ token, onUnauthorized }: Props) {
  const queryClient = useQueryClient();
  const workers = useWorkers(token);
  const customers = useQuery({
    queryKey: ['customers'],
    queryFn: ({ signal }) => readRegistry<Customer[]>('/api/v1/customers', token, signal),
    retry: false,
  });
  const [name, setName] = useState('');
  const [selectedId, setSelectedId] = useState('');
  const [customerId, setCustomerId] = useState<string | null>(null);
  const [enrollment, setEnrollment] = useState<Enrollment>();
  const [confirmRevoke, setConfirmRevoke] = useState(false);
  const change = useMutation({
    mutationFn: ({ path, method, name }: {
      path: string; method?: 'POST' | 'PUT' | 'DELETE'; name?: string;
    }) => postRegistry<Worker | Enrollment>(`/api/v1/workers${path}`, token,
      name === undefined ? undefined : { display_name: name }, method),
    onMutate: () => setEnrollment(undefined),
    onSuccess: async (result) => {
      if ('enrollment_token' in result) {
        setEnrollment(result);
        setSelectedId(result.worker_id);
        setName('');
      }
      setCustomerId(null);
      setConfirmRevoke(false);
      await queryClient.invalidateQueries({ queryKey: ['workers'] });
    },
  });
  const error = change.error ?? workers.error ?? customers.error;
  useEffect(() => {
    if (error instanceof Unauthorized) onUnauthorized();
  }, [error, onUnauthorized]);

  const selected = workers.data?.find((worker) => worker.id === selectedId);
  const path = `/${selectedId}`;
  function addWorker(event: FormEvent) {
    event.preventDefault();
    if (name.trim()) change.mutate({ path: '', name: name.trim() });
  }

  return (
    <main className="dashboard">
      <Stack>
        <h1>Workers</h1>
        {error && !(error instanceof Unauthorized) && <Alert color="red">{error.message}</Alert>}
        <form onSubmit={addWorker}>
          <Group align="end">
            <TextInput label="Worker name" value={name} onChange={(event) => setName(event.currentTarget.value)}
              maxLength={80} required />
            <Button type="submit" disabled={change.isPending}>Add worker</Button>
          </Group>
        </form>
        {enrollment && (
          <Alert title="Enroll this worker" withCloseButton onClose={() => setEnrollment(undefined)}>
            <Stack gap="xs">
              <Text>Run this command on the worker machine and paste the token at the hidden prompt.</Text>
              <Code>lza worker register --registry-url {window.location.origin}</Code>
              <Code>{enrollment.enrollment_token}</Code>
              <Text size="sm">Single use. Expires {new Date(enrollment.expires_at).toLocaleString()}.</Text>
            </Stack>
          </Alert>
        )}
        <Table>
          <Table.Thead><Table.Tr><Table.Th>Worker</Table.Th><Table.Th>Status</Table.Th><Table.Th>Last seen</Table.Th></Table.Tr></Table.Thead>
          <Table.Tbody>{workers.data?.map((worker) => (
            <Table.Tr key={worker.id}>
              <Table.Td><Button variant="subtle" onClick={() => {
                if (selectedId !== worker.id) setEnrollment(undefined);
                setSelectedId(worker.id);
                setCustomerId(null);
                setConfirmRevoke(false);
              }}>{worker.display_name}</Button></Table.Td>
              <Table.Td>{availability(worker)}</Table.Td>
              <Table.Td>{worker.last_seen_at ? new Date(worker.last_seen_at).toLocaleString() : 'Never'}</Table.Td>
            </Table.Tr>
          ))}</Table.Tbody>
        </Table>
        {selected && (
          <section className="table-panel">
            <Stack p="md" gap="sm">
              <h2>{selected.display_name}</h2>
              <Text size="sm">ID {selected.id} · Workbench {selected.workbench_version ?? '—'} · Protocol {selected.protocol_version ?? '—'}</Text>
              <Text>Reported operations {Object.keys(selected.supported_job_types).join(', ') || 'None'}</Text>
              <Text>Authorized operations {selected.authorized_job_types.join(', ')}</Text>
              <Text>Reported local customers {selected.local_customer_ids.join(', ') || 'None'}</Text>
              <Text fw={600}>Connected customers</Text>
              <Text size="sm">Customers connect automatically after an engineer completes connected init.</Text>
              {selected.authorized_customer_ids.map((id) => (
                <Group key={id}>
                  <Text>{customers.data?.find((customer) => customer.id === id)?.display_name ?? id}</Text>
                  <Badge variant="light">{selected.ready_customer_ids.includes(id) ? 'Local binding reported' : 'No eligible binding reported'}</Badge>
                  <Button size="xs" variant="subtle" disabled={change.isPending}
                    onClick={() => change.mutate({ path: `${path}/customers/${id}`, method: 'DELETE' })}>Block access</Button>
                </Group>
              ))}
              {selected.denied_customer_ids.map((id) => (
                <Group key={id}>
                  <Text>{customers.data?.find((customer) => customer.id === id)?.display_name ?? id}</Text>
                  <Badge color="red" variant="light">Blocked</Badge>
                  <Button size="xs" variant="subtle" disabled={change.isPending}
                    onClick={() => change.mutate({ path: `${path}/customers/${id}`, method: 'PUT' })}>Restore access</Button>
                </Group>
              ))}
              <Group align="end">
                <Select label="Customer access override" data={(customers.data ?? [])
                  .filter((customer) => !selected.authorized_customer_ids.includes(customer.id) && !selected.denied_customer_ids.includes(customer.id))
                  .map((customer) => ({ value: customer.id, label: `${customer.display_name} (${customer.id})` }))}
                value={customerId} onChange={setCustomerId} searchable />
                <Button disabled={!customerId || change.isPending}
                  onClick={() => change.mutate({ path: `${path}/customers/${customerId}`, method: 'PUT' })}>Allow access</Button>
                <Button color="red" variant="light" disabled={!customerId || change.isPending}
                  onClick={() => change.mutate({ path: `${path}/customers/${customerId}`, method: 'DELETE' })}>Block access</Button>
              </Group>
              <Group>
                {selected.state !== 'revoked' && <Button color="red" variant="light" disabled={change.isPending}
                  onClick={() => confirmRevoke ? change.mutate({ path: `${path}/revoke` }) : setConfirmRevoke(true)}>
                  {confirmRevoke ? 'Confirm revocation' : 'Revoke worker'}
                </Button>}
                {confirmRevoke && <Button variant="subtle" onClick={() => setConfirmRevoke(false)}>Cancel</Button>}
                {selected.state !== 'registered' && <Button variant="light" disabled={change.isPending}
                  onClick={() => change.mutate({ path: `${path}/enrollment` })}>New enrollment token</Button>}
              </Group>
            </Stack>
          </section>
        )}
      </Stack>
    </main>
  );
}
