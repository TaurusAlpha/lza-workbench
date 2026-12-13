import { Badge, NativeSelect, Table } from '@mantine/core';
import { useState } from 'react';
import type { components } from './api.generated';

type Installation = components['schemas']['InstallationListItem'];
type CurrentView = Installation['current_view'];
type ChangesPage = components['schemas']['ChangesPage'];
type ObservedChange = components['schemas']['ObservedChange'];

type RecentChanges = { count: number; warning: boolean };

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

export function summarizeRecentChanges(page: ChangesPage) {
  const byInstallation = new Map<string, RecentChanges>();
  for (const change of page.items) {
    const previous = byInstallation.get(change.installation_id);
    byInstallation.set(change.installation_id, {
      count: (previous?.count ?? 0) + 1,
      warning: Boolean(previous?.warning || change.severity === 'WARNING'),
    });
  }
  return { byInstallation, truncated: page.total > page.items.length };
}

export function RecentChangesCell({ installationId, recent, onOpen }: {
  installationId: string;
  recent: ReturnType<typeof summarizeRecentChanges> | undefined;
  onOpen: () => void;
}) {
  const { count, warning } = recent?.byInstallation.get(installationId) ?? { count: 0, warning: false };
  const description = !recent
    ? 'Recent count unavailable'
    : `${recent.truncated ? 'At least ' : ''}${count} changes in the last 7 days`;
  return (
    <Table.Td className={warning ? 'changes-warning' : undefined}>
      <button type="button" className="changes-count" onClick={onOpen}
        aria-label={`View observed changes for ${installationId}. ${description}${warning ? ', includes warnings' : ''}.`}>
        <span className={count === 0 ? 'secondary' : undefined}>
          {!recent ? '…' : recent.truncated ? `${count}+` : count || '—'}
        </span>
        {warning && <span className="changes-warning-label">Warning</span>}
      </button>
    </Table.Td>
  );
}

export function ObservedChangesList({ changes }: { changes: ObservedChange[] }) {
  if (!changes.length) return <p className="changes-empty">No observed changes</p>;
  return (
    <ol className="changes-list" aria-label="Changes, newest first">
      {changes.map((change) => {
        const warning = change.severity === 'WARNING';
        const context = Object.entries(change.context ?? {}).filter(([, value]) => value != null);
        return (
          <li key={`${change.current_snapshot_id}:${change.field}`}>
            <div className="change-heading">
              <strong className="change-category">{change.category.replaceAll('_', ' ')}</strong>
              <Badge variant={warning ? 'filled' : 'light'} color={warning ? 'orange' : 'gray'}>
                {change.severity}
              </Badge>
            </div>
            <code>{change.field}</code>
            <p className="change-values">
              <span>{change.previous_value}</span><span> → </span>
              <strong>{change.current_value}</strong>
            </p>
            <dl className="change-details">
              <div>
                <dt>Seen</dt>
                <dd><time dateTime={change.received_at} title={change.received_at}>{utcFormat.format(new Date(change.received_at))} UTC</time></dd>
              </div>
              {change.observed_at && (
                <div>
                  <dt>Observed</dt>
                  <dd><time dateTime={change.observed_at} title={change.observed_at}>{utcFormat.format(new Date(change.observed_at))} UTC</time></dd>
                </div>
              )}
              {context.map(([key, value]) => (
                <div key={key}>
                  <dt>{key.replaceAll('_', ' ')}</dt>
                  <dd><code>{value}</code></dd>
                </div>
              ))}
            </dl>
            <span className="secondary">Actor unknown</span>
          </li>
        );
      })}
    </ol>
  );
}

export function InstallationTable({ installations, changes, onOpenChanges }: {
  installations: Installation[];
  changes: ChangesPage | undefined;
  onOpenChanges: (installation: Installation) => void;
}) {
  const [customer, setCustomer] = useState('');
  const [status, setStatus] = useState('');
  const sorted = [...installations].sort((left, right) =>
    left.customer_name.localeCompare(right.customer_name) || left.id.localeCompare(right.id),
  );
  const customers = [...new Map(sorted.map((item) => [item.customer_id, item.customer_name]))];
  const rows = sorted.filter((item) =>
    (!customer || item.customer_id === customer) && (!status || item.status === status),
  );
  const recent = changes && summarizeRecentChanges(changes);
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
        <Table.ScrollContainer minWidth={1340} type="native">
          <Table verticalSpacing="md" horizontalSpacing="md">
            <Table.Thead><Table.Tr>
              {['Customer', 'Installation ID', 'Status', 'Management account', 'Home region', 'LZA versions',
                ...Object.values(resourceLabels), 'Last observation'].map((label) => <Table.Th key={label} scope="col">{label}</Table.Th>)}
              <Table.Th scope="col">Observed changes <span className="changes-window">Last 7 days</span></Table.Th>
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
                  <RecentChangesCell installationId={item.id} recent={recent} onOpen={() => onOpenChanges(item)} />
                </Table.Tr>
              );
            })}</Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </section>
  );
}
