import { MantineProvider } from '@mantine/core';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, test } from 'vitest';
import type { components } from './api.generated';
import { CustomerDetail } from './CustomerDetail';

type Customer = components['schemas']['CustomerResponse'];
type Generation = components['schemas']['GenerationResponse'];

const customer: Customer = {
  id: 'example',
  display_name: 'Example Customer',
  expected_management_account_id: '123456789012',
  expected_home_region: 'eu-west-1',
  expected_installer_stack_name: 'AWSAccelerator-InstallerStack',
  created_at: '2026-12-01T10:00:00Z',
};

function renderDetail(generations: Generation[], job: Partial<components['schemas']['JobView']> | null = null) {
  const queryClient = new QueryClient();
  queryClient.setQueryDefaults(['customer-generations', customer.id], { staleTime: Infinity });
  queryClient.setQueryData(['customer-generations', customer.id], generations);
  queryClient.setQueryData(['publication', customer.id], job);
  return renderToStaticMarkup(
    <MantineProvider>
      <QueryClientProvider client={queryClient}>
        <CustomerDetail customer={customer} token="test-token" onBack={() => undefined}
          onUnauthorized={() => undefined} />
      </QueryClientProvider>
    </MantineProvider>,
  );
}

const activeGeneration: Generation = {
  id: 'g-active',
  customer_id: customer.id,
  installer_stack_id: null,
  status: 'ACTIVE',
  opened_by_collection_started_at: null,
  closed_at: null,
  closed_reason: null,
  created_at: '2026-12-01T10:00:00Z',
};

test('shows the active generation and its lifecycle status on customer detail', () => {
  const html = renderDetail([activeGeneration]);
  expect(html).toContain('Active generation');
  expect(html).toContain('g-active');
  expect(html).toContain('>ACTIVE</span>');
});

test('explains customers with no active generation while retaining closed history', () => {
  const closed = {
    ...activeGeneration,
    id: 'g-closed',
    status: 'CLOSED' as const,
    closed_at: '2026-12-10T10:00:00Z',
    closed_reason: 'Reinstall',
  };
  const html = renderDetail([closed]);
  expect(html).toContain('No active generation');
  expect(html).toContain('g-closed · CLOSED');
});

test('shows publication state and safe failure details', () => {
  const queued = renderDetail([], { status: 'queued' });
  expect(queued).toContain('Publish status now');
  expect(queued).toContain('queued');
  const failed = renderDetail([], {
    status: 'failed', error_code: 'AWS_CONTEXT_MISMATCH', error_summary: 'Check AWS authentication.',
  });
  expect(failed).toContain('AWS_CONTEXT_MISMATCH');
  expect(failed).toContain('Check AWS authentication.');
});
