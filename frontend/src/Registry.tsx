import { Alert, Button, Drawer, Loader, PasswordInput, TextInput } from '@mantine/core';
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Workers } from './Workers';
import { CustomerDetail } from './CustomerDetail';
import { CustomerTable } from './CustomerTable';
import type { components } from './api.generated';
import { postRegistry, readRegistry, Unauthorized } from './registryApi';

type Customer = components['schemas']['CustomerResponse'];
type CustomerCreate = components['schemas']['CustomerCreate'];
type Customers = Customer[];
type RecentChanges = components['schemas']['ChangesPage'];

const RECENT_CHANGES_WINDOW = 7 * 24 * 60 * 60 * 1000;
const registryQueryOptions = { retry: false, refetchOnWindowFocus: false } as const;

function SignIn({ onSubmit, rejected = false }: { onSubmit: (token: string) => void; rejected?: boolean }) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const token = String(new FormData(event.currentTarget).get('token') ?? '').trim();
    if (token) {
      event.currentTarget.reset();
      onSubmit(token);
    }
  }
  return (
    <main className="signin-layout">
      <section className="signin-card">
        <h1>Sign in to the registry</h1>
        <form onSubmit={submit}>
          <PasswordInput
            name="token"
            label="Administrator token"
            autoComplete="off"
            required
            error={rejected ? 'The registry rejected this token. Enter a valid administrator token.' : undefined}
          />
          <Button type="submit" fullWidth mt="lg">Sign in</Button>
        </form>
      </section>
    </main>
  );
}

function CustomerList({ token, onUnauthorized, onOpenCustomer }: {
  token: string;
  onUnauthorized: () => void;
  onOpenCustomer: (customer: Customer) => void;
}) {
  const queryClient = useQueryClient();
  const [registrationOpen, setRegistrationOpen] = useState(false);
  const [registrationError, setRegistrationError] = useState('');
  const [registering, setRegistering] = useState(false);
  const customersQuery = useQuery({
    ...registryQueryOptions,
    queryKey: ['customers'],
    queryFn: ({ signal }) => readRegistry<Customers>('/api/v1/customers', token, signal),
  });
  const recentQuery = useQuery({
    ...registryQueryOptions,
    queryKey: ['recent-changes'],
    queryFn: ({ signal }) => {
      const since = new Date(Date.now() - RECENT_CHANGES_WINDOW).toISOString();
      const params = new URLSearchParams({ since, limit: '200' });
      return readRegistry<RecentChanges>(`/api/v1/changes?${params}`, token, signal);
    },
  });
  const rejected = customersQuery.error instanceof Unauthorized || recentQuery.error instanceof Unauthorized;
  useEffect(() => {
    if (rejected) onUnauthorized();
  }, [onUnauthorized, rejected]);
  useEffect(() => {
    const timer = window.setInterval(() => {
      void queryClient.refetchQueries({ type: 'active' }, { cancelRefetch: false });
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [queryClient]);

  async function registerCustomer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setRegistering(true);
    setRegistrationError('');
    const form = new FormData(event.currentTarget);
    const body: CustomerCreate = {
      id: String(form.get('id') ?? '').trim(),
      display_name: String(form.get('display_name') ?? '').trim(),
      expected_management_account_id: String(form.get('expected_management_account_id') ?? '').trim(),
      expected_home_region: String(form.get('expected_home_region') ?? '').trim(),
      expected_installer_stack_name: String(form.get('expected_installer_stack_name') ?? '').trim(),
    };
    try {
      const customer = await postRegistry<Customer>('/api/v1/customers', token, body);
      await queryClient.invalidateQueries({ queryKey: ['customers'] });
      setRegistrationOpen(false);
      onOpenCustomer(customer);
    } catch (error) {
      if (error instanceof Unauthorized) {
        onUnauthorized();
      } else {
        setRegistrationError(error instanceof Error ? error.message : 'Customer registration failed.');
      }
    } finally {
      setRegistering(false);
    }
  }

  return (
    <main className="dashboard">
      <div className="page-heading">
        <div>
          <h1>Customers</h1>
          <p>Customers appear here after an engineer connects an existing deployment with <code>lza init --connected</code>.</p>
        </div>
        <div className="heading-actions">
          {customersQuery.data && <span className="refresh-note">Refreshes every minute</span>}
          <Button onClick={() => setRegistrationOpen(true)}>Register manually</Button>
        </div>
      </div>
      {customersQuery.isPending && <div className="notice" role="status"><Loader size="sm" /> Loading customers…</div>}
      {customersQuery.isError && !(customersQuery.error instanceof Unauthorized) && (
        <Alert color="red" title="Unable to load customers" role="alert" mb="md">
          {customersQuery.error instanceof Error ? customersQuery.error.message : 'Check that the registry service is running.'}
          <Button variant="subtle" size="compact-sm" ml="sm" onClick={() => void customersQuery.refetch()}>Retry</Button>
        </Alert>
      )}
      {recentQuery.isError && !(recentQuery.error instanceof Unauthorized) && (
        <Alert color="red" title="Unable to load recent changes" role="alert" mb="md">
          {recentQuery.error instanceof Error ? recentQuery.error.message : 'Check that the registry service is running.'}
          <Button variant="subtle" size="compact-sm" ml="sm" onClick={() => void recentQuery.refetch()}>Retry</Button>
        </Alert>
      )}
      {customersQuery.data && (
        <CustomerTable customers={customersQuery.data} changes={recentQuery.data}
          onOpenCustomer={onOpenCustomer} />
      )}
      <Drawer opened={registrationOpen} onClose={() => setRegistrationOpen(false)} title="Register customer"
        position="right" size={480}>
        <form className="registration-form" onSubmit={registerCustomer}>
          <TextInput name="id" label="Customer ID" description="Lowercase letters, numbers, and hyphens."
            required pattern="[a-z0-9-]+" maxLength={63} />
          <TextInput name="display_name" label="Display name" required />
          <TextInput name="expected_management_account_id" label="Management account ID"
            required pattern="[0-9]{12}" minLength={12} maxLength={12} />
          <TextInput name="expected_home_region" label="Home region" required
            placeholder="eu-west-1" />
          <TextInput name="expected_installer_stack_name" label="Installer stack name"
            required defaultValue="AWSAccelerator-InstallerStack" />
          {registrationError && (
            <Alert color="red" title="Unable to register customer" role="alert">
              {registrationError}
            </Alert>
          )}
          <Button type="submit" loading={registering}>Register customer</Button>
        </form>
      </Drawer>
    </main>
  );
}

export function Registry() {
  const [session, setSession] = useState<{ token: string; client: QueryClient; revision: number }>();
  const [rejected, setRejected] = useState(false);
  const [customer, setCustomer] = useState<Customer>();
  const [showWorkers, setShowWorkers] = useState(false);

  const signIn = useCallback((token: string) => {
    setRejected(false);
    setSession((current) => ({
      token,
      client: new QueryClient(),
      revision: (current?.revision ?? 0) + 1,
    }));
  }, []);
  const onUnauthorized = useCallback(() => {
    setSession(undefined);
    setCustomer(undefined);
    setRejected(true);
    setShowWorkers(false);
  }, []);

  return (
    <>
      <header className="masthead">
        <div className="brand-mark" aria-hidden="true"><i /><i /><i /></div>
        <span>LZA Registry</span>
        {session && (
          <>
            <Button variant="subtle" onClick={() => { setCustomer(undefined); setShowWorkers(false); }}>Customers</Button>
            <Button variant="subtle" onClick={() => { setCustomer(undefined); setShowWorkers(true); }}>Workers</Button>
          </>
        )}
        <a href="/registry/README.md">Registry guide</a>
      </header>
      {session ? (
        <QueryClientProvider key={session.revision} client={session.client}>
          {showWorkers ? (
            <Workers token={session.token} onUnauthorized={onUnauthorized} />
          ) : customer ? (
            <CustomerDetail customer={customer} token={session.token}
              onBack={() => setCustomer(undefined)} onUnauthorized={onUnauthorized} />
          ) : (
            <CustomerList token={session.token} onUnauthorized={onUnauthorized}
              onOpenCustomer={setCustomer} />
          )}
        </QueryClientProvider>
      ) : <SignIn rejected={rejected} onSubmit={signIn} />}
    </>
  );
}
