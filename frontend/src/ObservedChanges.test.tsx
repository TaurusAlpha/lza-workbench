import { MantineProvider, Table } from '@mantine/core';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, test } from 'vitest';
import { ObservedChangesList, RecentChangesCell, summarizeRecentChanges } from './CustomerTable';
import type { components } from './api.generated';

type ObservedChange = components['schemas']['ObservedChange'];
type ChangesPage = components['schemas']['ChangesPage'];

const absence: ObservedChange = {
  customer_id: 'example',
  generation_id: 'g-one',
  field: 'installer_stack',
  category: 'resource_absent',
  severity: 'WARNING',
  previous_value: 'observed',
  current_value: 'absent',
  previous_snapshot_id: 1,
  current_snapshot_id: 2,
  observed_at: null,
  received_at: '2026-12-12T09:58:56.123456Z',
  actor: 'unknown',
};

function renderCount(page: ChangesPage, customerId = 'example') {
  return renderToStaticMarkup(
    <MantineProvider>
      <Table><Table.Tbody><Table.Tr>
        <RecentChangesCell customerId={customerId} recent={summarizeRecentChanges(page)}
          onOpen={() => undefined} />
      </Table.Tr></Table.Tbody></Table>
    </MantineProvider>,
  );
}

test('labels a truncated count as a lower bound, including rows missing from the returned page', () => {
  const page = {
    items: [
      absence,
      { ...absence, current_snapshot_id: 3 },
      { ...absence, customer_id: 'other' },
    ],
    total: 4,
  };
  expect(renderCount(page)).toContain('>2+</span>');
  expect(renderCount(page, 'other-customer')).toContain('>0+</span>');
});

test('highlights a warning for the affected customer only', () => {
  const page = { items: [absence], total: 1 };
  expect(renderCount(page)).toMatch(/class="[^"]*\bchanges-warning\b/);
  expect(renderCount(page)).toContain('>Warning</span>');
  expect(renderCount(page, 'other')).not.toContain('changes-warning');
  expect(renderCount(page, 'other')).toContain('>—</span>');
});

test('shows an absent value, the receipt tooltip, and Actor unknown in the history', () => {
  const html = renderToStaticMarkup(
    <MantineProvider><ObservedChangesList changes={[absence]} /></MantineProvider>,
  );
  expect(html).toContain('>absent</strong>');
  expect(html).toContain('Actor unknown');
  expect(html).toContain(`title="${absence.received_at}"`);
});

test('shows the empty history message', () => {
  expect(renderToStaticMarkup(<ObservedChangesList changes={[]} />)).toContain('No observed changes');
});
