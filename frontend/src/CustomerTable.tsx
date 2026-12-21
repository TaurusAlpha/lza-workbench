import { Badge, VisuallyHidden } from '@mantine/core';
import type { components } from './api.generated';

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

export type ObservationStatusTone = 'healthy' | 'failed' | 'stale' | 'neutral';

export function classifyObservationStatus(
  observation: CurrentView[keyof CurrentView],
  value: string | null | undefined,
  kind?: 'stack' | 'pipeline' | 'repository',
): ObservationStatusTone {
  if (observation.stale || (observation.latest_outcome && observation.latest_outcome !== 'OBSERVED' && observation.latest_outcome !== 'ABSENT')) {
    return 'stale';
  }
  if (observation.latest_outcome !== 'OBSERVED' || !value) {
    return 'neutral';
  }
  if (kind === 'stack') {
    if (value === 'CREATE_COMPLETE' || value === 'UPDATE_COMPLETE' || value === 'IMPORT_COMPLETE') return 'healthy';
    if (value.includes('FAILED') || value.includes('ROLLBACK')) return 'failed';
  }
  if (kind === 'pipeline') {
    if (value === 'Succeeded') return 'healthy';
    if (value === 'Failed' || value === 'Stopped') return 'failed';
  }
  return 'neutral';
}

function sameCheckWindow(observedAt: string | null | undefined, referenceTimestamp: string | null | undefined) {
  if (!observedAt || !referenceTimestamp) return false;
  const observedMs = Date.parse(observedAt);
  const referenceMs = Date.parse(referenceTimestamp);
  return Number.isFinite(observedMs) && Number.isFinite(referenceMs) && Math.abs(referenceMs - observedMs) <= 120_000;
}

export function Observation({ observation, value, monospace, referenceTimestamp }: {
  observation: CurrentView[keyof CurrentView];
  value: string | null | undefined;
  monospace?: boolean;
  referenceTimestamp?: string | null;
}) {
  const valueClass = [
    'status-field-value',
    monospace ? 'identifier' : '',
    observation.stale ? 'stale-value' : '',
  ].filter(Boolean).join(' ');
  const showAge = !observation.stale
    && observation.latest_outcome === 'OBSERVED'
    && observation.age_seconds !== null
    && !sameCheckWindow(observation.observed_at, referenceTimestamp);
  return (
    <div className="observation">
      <span className={valueClass}>{value ?? '—'}</span>
      {observation.stale ? (
        <div className="stale-note">
          <span>Stale · {age(observation.age_seconds)}</span>
          {observation.latest_outcome && <span>{observation.latest_outcome}</span>}
        </div>
      ) : observation.latest_outcome && observation.latest_outcome !== 'OBSERVED' ? (
        <span className="secondary">{observation.latest_outcome}</span>
      ) : showAge && (
        <span className="secondary">Observed {age(observation.age_seconds)}</span>
      )}
    </div>
  );
}

export function VersionSummary({ configured, deployed }: {
  configured: CurrentView['configured_lza_version']; deployed: CurrentView['deployed_lza_version'];
}) {
  const configuredVersion = configured.value?.replace(/^release\//, '');
  const deployedVersion = deployed.value?.replace(/^release\//, '');
  const mismatch = Boolean(configuredVersion && deployedVersion && configuredVersion !== deployedVersion);
  const stale = configured.stale || deployed.stale;
  const label = mismatch
    ? `LZA cfg ${configuredVersion} / dep ${deployedVersion}`
    : configuredVersion && deployedVersion
      ? `LZA ${deployedVersion}`
      : deployedVersion
        ? `LZA dep ${deployedVersion}`
        : configuredVersion
          ? `LZA cfg ${configuredVersion}`
          : 'LZA —';
  const outcome = !configuredVersion && !deployedVersion
    ? (configured.latest_outcome && configured.latest_outcome !== 'OBSERVED'
      ? configured.latest_outcome
      : deployed.latest_outcome && deployed.latest_outcome !== 'OBSERVED'
        ? deployed.latest_outcome
        : null)
    : null;
  const className = [
    'version-summary',
    mismatch ? 'version-mismatch' : '',
    stale ? 'stale-value' : '',
  ].filter(Boolean).join(' ');
  return (
    <span className={className} title={mismatch ? 'Configured and deployed LZA versions differ' : undefined}>
      <span>{label}</span>
      {stale && <span className="stale-note">stale</span>}
      {outcome && <span className="secondary">{outcome}</span>}
    </span>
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

export function RecentChangeCount({ customerId, recent, loading }: {
  customerId: string;
  recent: ReturnType<typeof summarizeRecentChanges> | undefined;
  loading: boolean;
}) {
  const { count, warning } = recent?.byCustomer.get(customerId) ?? { count: 0, warning: false };
  if (recent && !recent.truncated && count === 0) return null;
  const description = recent
    ? `${recent.truncated ? 'At least ' : ''}${count} observed changes in the last 7 days`
    : loading ? 'Loading recent change count' : 'Recent change count unavailable';
  const className = warning
    ? 'changes-count changes-warning'
    : recent && count > 0
      ? 'changes-count changes-active'
      : 'changes-count';
  return (
    <div className={className} title={description}>
      <span aria-hidden="true">{recent ? (recent.truncated ? `${count}+` : count) : (loading ? '…' : 'N/A')}</span>
      <VisuallyHidden>{description}</VisuallyHidden>
      {warning && <span className="changes-warning-label">Warning</span>}
    </div>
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
