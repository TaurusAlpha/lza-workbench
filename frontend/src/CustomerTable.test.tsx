import { MantineProvider } from '@mantine/core';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, test } from 'vitest';
import { Observation, Versions } from './CustomerTable';
import type { components } from './api.generated';

type VersionObservation = components['schemas']['SnapshotCurrentView']['configured_lza_version'];

const fresh: VersionObservation = {
  value: 'v1.16.0',
  last_observed_value: 'v1.16.0',
  observed_at: '2026-12-12T09:58:56Z',
  age_seconds: 30,
  latest_outcome: 'OBSERVED',
  stale: false,
};

test('retains and dims the last value with the age and latest outcome', () => {
  const html = renderToStaticMarkup(
    <Observation value="Succeeded" observation={{ ...fresh, value: 'Succeeded',
      stale: true, age_seconds: 180, latest_outcome: 'ACCESS_DENIED' }} />,
  );
  expect(html).toContain('class="stale-value">Succeeded');
  expect(html).toContain('3 min ago');
  expect(html).toContain('ACCESS_DENIED');
});

test('shows a mismatch only for two different known versions', () => {
  const render = (deployed: string | null) => renderToStaticMarkup(
    <MantineProvider>
      <Versions configured={{ ...fresh, value: 'release/v1.16.0' }} deployed={{ ...fresh, value: deployed }} />
    </MantineProvider>,
  );
  expect(render('v1.15.0')).toContain('Version mismatch');
  expect(render('v1.16.0')).not.toContain('Version mismatch');
  expect(render(null)).not.toContain('Version mismatch');
});
