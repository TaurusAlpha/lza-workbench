import { Badge, Table } from '@mantine/core';
import type { components } from './api.generated';

type Customer = components['schemas']['CustomerResponse'];
type CurrentView = components['schemas']['GenerationDetail']['current_view'];
type ChangesPage = components['schemas']['ChangesPage'];
type ObservedChange = components['schemas']['ObservedChange'];

type RecentChanges = { count: number; warning: boolean };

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

export function summarizeRecentChanges(page: ChangesPage) {
  const byCustomer = new Map<string, RecentChanges>();
  for (const change of page.items) {
    const previous = byCustomer.get(change.customer_id);
    byCustomer.set(change.customer_id, {
      count: (previous?.count ?? 0) + 1,
      warning: Boolean(previous?.warning || change.severity === 'WARNING'),
    });
  }
  return { byCustomer, truncated: page.total > page.items.length };
}

export function RecentChangesCell({ customerId, recent, onOpen }: {
  customerId: string;
  recent: ReturnType<typeof summarizeRecentChanges> | undefined;
  onOpen: () => void;
}) {
  const { count, warning } = recent?.byCustomer.get(customerId) ?? { count: 0, warning: false };
  const description = !recent
    ? 'Recent count unavailable'
    : `${recent.truncated ? 'At least ' : ''}${count} changes in the last 7 days`;
  return (
    <Table.Td className={warning ? 'changes-warning' : undefined}>
      <button type="button" className="changes-count" onClick={onOpen}
        aria-label={`View customer history for ${customerId}. ${description}${warning ? ', includes warnings' : ''}.`}>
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

export function CustomerTable({ customers, changes, onOpenCustomer }: {
  customers: Customer[];
  changes: ChangesPage | undefined;
  onOpenCustomer: (customer: Customer) => void;
}) {
  const sorted = [...customers].sort((left, right) =>
    left.display_name.localeCompare(right.display_name) || left.id.localeCompare(right.id),
  );
  const recent = changes && summarizeRecentChanges(changes);
  return (
    <section className="table-panel" aria-label="Customers">
      <div className="table-toolbar">
        <span>{customers.length} {customers.length === 1 ? 'customer' : 'customers'}</span>
      </div>
      {!customers.length ? (
        <div className="empty">
          <h2>No customers registered</h2>
          <p>Register a customer to begin tracking generations and published observations.</p>
        </div>
      ) : (
        <Table.ScrollContainer minWidth={860} type="native">
          <Table verticalSpacing="md" horizontalSpacing="md">
            <Table.Thead><Table.Tr>
              {['Customer', 'Customer ID', 'Management account', 'Home region'].map((label) => <Table.Th key={label} scope="col">{label}</Table.Th>)}
              <Table.Th scope="col">Observed changes <span className="changes-window">Last 7 days</span></Table.Th>
            </Table.Tr></Table.Thead>
            <Table.Tbody>{sorted.map((customer) => (
              <Table.Tr key={customer.id}>
                <Table.Th scope="row" className="customer">{customer.display_name}</Table.Th>
                <Table.Td className="identifier">
                  <button type="button" className="customer-link" onClick={() => onOpenCustomer(customer)}>
                    {customer.id}
                  </button>
                </Table.Td>
                <Table.Td className="identifier">{customer.expected_management_account_id}</Table.Td>
                <Table.Td className="identifier">{customer.expected_home_region}</Table.Td>
                <RecentChangesCell customerId={customer.id} recent={recent}
                  onOpen={() => onOpenCustomer(customer)} />
              </Table.Tr>
            ))}</Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </section>
  );
}
