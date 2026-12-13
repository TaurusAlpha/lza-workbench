import { Badge, NativeSelect, Table } from '@mantine/core';
import { useState } from 'react';
import type { components } from './api.generated';

type Installation = components['schemas']['InstallationListItem'];
type CurrentView = Installation['current_view'];

const resourceLabels = {
  installer_stack: 'Installer stack',
  configuration_repository: 'Configuration repository',
  configuration_pipeline: 'Configuration pipeline',
  installer_pipeline: 'Installer pipeline',
} as const;

const utcFormat = new Intl.DateTimeFormat('en', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC',
});

function age(seconds: number | null) {
  if (seconds === null) return 'Age unknown';
  if (seconds < 60) return '<1 min ago';
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

export function Observation({ observation, value }: {
  observation: CurrentView[keyof CurrentView]; value: string | null | undefined;
}) {
  return (
    <div className="observation">
      <span className={observation.stale ? 'stale-value' : undefined}>{value ?? '—'}</span>
      {observation.stale ? (
        <div className="stale-note">
          <span>Stale · {age(observation.age_seconds)}</span>
          {observation.latest_outcome && <span>{observation.latest_outcome}</span>}
        </div>
      ) : observation.latest_outcome && observation.latest_outcome !== 'OBSERVED' && (
        <span className="secondary">{observation.latest_outcome}</span>
      )}
    </div>
  );
}

export function Versions({ configured, deployed }: {
  configured: CurrentView['configured_lza_version']; deployed: CurrentView['deployed_lza_version'];
}) {
  // The publisher may prefix the configured version with its release branch.
  const configuredVersion = configured.value?.replace(/^release\//, '');
  const deployedVersion = deployed.value?.replace(/^release\//, '');
  const mismatch = configuredVersion && deployedVersion && configuredVersion !== deployedVersion;
  return (
    <div className="versions">
      <div><span className="secondary">Configured</span><Observation observation={configured} value={configured.value} /></div>
      <div><span className="secondary">Deployed</span><Observation observation={deployed} value={deployed.value} /></div>
      {mismatch && <Badge variant="light" color="orange" size="sm">Version mismatch</Badge>}
    </div>
  );
}

function LastObservation({ installation }: { installation: Installation }) {
  const latest = Object.keys(resourceLabels)
    .map((key) => installation.current_view[key as keyof typeof resourceLabels])
    .filter((resource) => resource.observed_at !== null)
    .sort((left, right) => Date.parse(right.observed_at!) - Date.parse(left.observed_at!))[0];
  return (
    <div className="observation">
      {latest?.observed_at ? (
        <>
          <time dateTime={latest.observed_at} title={latest.observed_at}>{utcFormat.format(new Date(latest.observed_at))} UTC</time>
          <span className="secondary">{age(latest.age_seconds)}</span>
        </>
      ) : <span className="secondary">No observations</span>}
      {installation.stale && (
        <span className="stale-note">
          {installation.last_received_at
            ? `Stale · last snapshot ${age(installation.seconds_since_last_snapshot)}`
            : 'Stale · no snapshot received'}
        </span>
      )}
    </div>
  );
}

export function InstallationTable({ installations }: { installations: Installation[] }) {
  const [customer, setCustomer] = useState('');
  const [status, setStatus] = useState('');
  const sorted = [...installations].sort((left, right) =>
    left.customer_name.localeCompare(right.customer_name) || left.id.localeCompare(right.id),
  );
  const customers = [...new Map(sorted.map((item) => [item.customer_id, item.customer_name]))];
  const rows = sorted.filter((item) =>
    (!customer || item.customer_id === customer) && (!status || item.status === status),
  );
  return (
    <section className="table-panel" aria-label="Installations">
      <div className="table-toolbar">
        <span>{rows.length} {rows.length === 1 ? 'installation' : 'installations'}</span>
        <div className="filters">
          <NativeSelect aria-label="Customer" value={customer} onChange={(event) => setCustomer(event.currentTarget.value)}
            data={[{ value: '', label: 'All customers' }, ...(customer && !customers.some(([id]) => id === customer) ? [customer] : []),
              ...customers.map(([value, label]) => ({ value, label }))]} />
          <NativeSelect aria-label="Installation lifecycle" value={status} onChange={(event) => setStatus(event.currentTarget.value)}
            data={[{ value: '', label: 'All statuses' }, { value: 'ACTIVE', label: 'Active' }, { value: 'CLOSED', label: 'Closed' }]} />
        </div>
      </div>
      {!rows.length ? (
        <div className="empty">
          <h2>{installations.length ? 'No matching installations' : 'No installations registered'}</h2>
          <p>{installations.length ? 'Try a different customer or status.' : <>Register an installation using the instructions in the <a href="/registry/README.md">registry README</a>.</>}</p>
        </div>
      ) : (
        <Table.ScrollContainer minWidth={1230} type="native">
          <Table verticalSpacing="md" horizontalSpacing="md">
            <Table.Thead><Table.Tr>
              {['Customer', 'Installation ID', 'Status', 'Management account', 'Home region', 'LZA versions',
                ...Object.values(resourceLabels), 'Last observation'].map((label) => <Table.Th key={label} scope="col">{label}</Table.Th>)}
            </Table.Tr></Table.Thead>
            <Table.Tbody>{rows.map((item) => {
              const view = item.current_view;
              return (
                <Table.Tr key={item.id} className={item.status === 'CLOSED' ? 'closed' : undefined}>
                  <Table.Th scope="row" className="customer">{item.customer_name}</Table.Th>
                  <Table.Td className="identifier">{item.id}</Table.Td>
                  <Table.Td><Badge variant="light" color={item.status === 'ACTIVE' ? 'teal' : 'gray'}>{item.status}</Badge></Table.Td>
                  <Table.Td className="identifier">{item.expected_management_account_id}</Table.Td>
                  <Table.Td className="identifier">{item.expected_home_region}</Table.Td>
                  <Table.Td><Versions configured={view.configured_lza_version} deployed={view.deployed_lza_version} /></Table.Td>
                  <Table.Td><Observation observation={view.installer_stack} value={view.installer_stack.value?.status} /></Table.Td>
                  <Table.Td><Observation observation={view.configuration_repository} value={view.configuration_repository.value?.location ?? view.configuration_repository.value?.type} /></Table.Td>
                  <Table.Td><Observation observation={view.configuration_pipeline} value={view.configuration_pipeline.value?.status} /></Table.Td>
                  <Table.Td><Observation observation={view.installer_pipeline} value={view.installer_pipeline.value?.status} /></Table.Td>
                  <Table.Td><LastObservation installation={item} /></Table.Td>
                </Table.Tr>
              );
            })}</Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </section>
  );
}
