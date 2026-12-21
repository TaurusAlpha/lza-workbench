import {
  Alert, Button, Drawer, Loader, PasswordInput, TextInput, useMantineColorScheme,
} from '@mantine/core';
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { Workers } from './Workers';
import { CustomerDetail } from './CustomerDetail';
import { RecentChangeCount, summarizeRecentChanges } from './CustomerTable';
import type { components } from './api.generated';
import { postRegistry, readRegistry, Unauthorized } from './registryApi';

type Customer = components['schemas']['CustomerResponse'];
type CustomerCreate = components['schemas']['CustomerCreate'];
type Customers = Customer[];
type RecentChanges = components['schemas']['ChangesPage'];

const RECENT_CHANGES_WINDOW = 7 * 24 * 60 * 60 * 1000;
const registryQueryOptions = { retry: false, refetchOnWindowFocus: false } as const;

function SignIn({ onSubmit, expired }: { onSubmit: () => void; expired?: boolean }) {
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const username = String(fields.get('username') ?? '').trim();
    const password = String(fields.get('password') ?? '');
    form.reset();
    setError('');
    setPending(true);
    try {
      await postRegistry('/api/v1/auth/login', { username, password });
      onSubmit();
    } catch (cause) {
      setError(cause instanceof Unauthorized ? 'Sign-in failed.' :
        cause instanceof Error ? cause.message : 'Unable to sign in.');
    } finally {
      setPending(false);
    }
  }
  return (
    <main className="signin-layout">
      <section className="signin-card">
        <h1>Sign in to the registry</h1>
        <form onSubmit={submit}>
          <TextInput name="username" label="Username" autoComplete="username" required />
          <PasswordInput mt="md" name="password" label="Password" autoComplete="current-password" required />
          {(error || expired) && <Alert mt="md" color="red">{error || 'Your session expired. Sign in again.'}</Alert>}
          <Button type="submit" loading={pending} fullWidth mt="lg">Sign in</Button>
        </form>
      </section>
    </main>
  );
}

const customersHash = '#/customers';
const workersHash = '#/workers';

type Route = { page: 'customers'; customerId?: string } | { page: 'workers' } | { page: 'invalid' };

function readRoute(): Route {
  const hash = window.location.hash;
  if (!hash || hash === customersHash) return { page: 'customers' };
  if (hash === workersHash) return { page: 'workers' };
  const match = /^#\/customers\/([^/]+)$/.exec(hash);
  if (match) {
    try {
      return { page: 'customers', customerId: decodeURIComponent(match[1]) };
    } catch {
      return { page: 'invalid' };
    }
  }
  return { page: 'invalid' };
}

function customerHash(id: string) {
  return `${customersHash}/${encodeURIComponent(id)}`;
}

const MIN_WIDTH = 240;
const MAX_WIDTH = 460;

function CustomerWorkspace({ route, collapsed, onExpandSidebar, onToggleSidebar, onUnauthorized }: {
  route: Exclude<Route, { page: 'workers' }>;
  collapsed: boolean;
  onExpandSidebar: () => void;
  onToggleSidebar: () => void;
  onUnauthorized: () => void;
}) {
  const customerId = route.page === 'customers' ? route.customerId : undefined;
  const client = useQueryClient();
  const [search, setSearch] = useState('');
  const [width, setWidth] = useState(300);
  const [registrationOpen, setRegistrationOpen] = useState(false);
  const customers = useQuery({
    ...registryQueryOptions,
    queryKey: ['customers'],
    queryFn: ({ signal }) => readRegistry<Customers>('/api/v1/customers', signal),
  });
  const recent = useQuery({
    ...registryQueryOptions,
    queryKey: ['recent-changes'],
    queryFn: ({ signal }) => {
      const since = new Date(Date.now() - RECENT_CHANGES_WINDOW).toISOString();
      const params = new URLSearchParams({ since, limit: '200' });
      return readRegistry<RecentChanges>(`/api/v1/changes?${params}`, signal);
    },
  });
  const registration = useMutation({
    mutationFn: (body: CustomerCreate) => postRegistry<Customer>('/api/v1/customers', body),
    onSuccess: async (customer) => {
      await client.cancelQueries({ queryKey: ['customers'] });
      client.setQueryData<Customers>(['customers'], (previous) => [
        ...(previous ?? []).filter(({ id }) => id !== customer.id), customer,
      ]);
      void client.invalidateQueries({ queryKey: ['customers'] });
    },
  });
  const rejected = [customers.error, recent.error, registration.error]
    .some((error) => error instanceof Unauthorized);
  useEffect(() => {
    if (rejected) onUnauthorized();
  }, [onUnauthorized, rejected]);
  useEffect(() => {
    const timer = window.setInterval(() => {
      void client.refetchQueries({
        type: 'active', predicate: (query) => query.queryKey[0] !== 'workers',
      }, { cancelRefetch: false });
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [client]);

  const sorted = useMemo(() => [...(customers.data ?? [])].sort((left, right) =>
    left.display_name.localeCompare(right.display_name) || left.id.localeCompare(right.id),
  ), [customers.data]);
  const counts = useMemo(() => recent.data && summarizeRecentChanges(recent.data), [recent.data]);
  const term = search.trim().toLowerCase();
  const visible = sorted.filter((customer) =>
    [customer.display_name, customer.id, customer.expected_home_region]
      .some((value) => value.toLowerCase().includes(term)),
  );
  const selected = sorted.find((customer) => customer.id === customerId);
  const customerError = customers.isError && !(customers.error instanceof Unauthorized);
  const registrationError = registration.error instanceof Unauthorized ? '' : registration.error?.message;

  function registerCustomer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body: CustomerCreate = {
      id: String(form.get('id') ?? '').trim(),
      display_name: String(form.get('display_name') ?? '').trim(),
      expected_management_account_id: String(form.get('expected_management_account_id') ?? '').trim(),
      expected_home_region: String(form.get('expected_home_region') ?? '').trim(),
      expected_installer_stack_name: String(form.get('expected_installer_stack_name') ?? '').trim(),
    };
    registration.mutate(body, {
      onSuccess: (customer) => {
        setRegistrationOpen(false);
        setSearch('');
        onExpandSidebar();
        window.location.hash = customerHash(customer.id);
      },
    });
  }

  function resize(width: number) {
    setWidth(Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, width)));
  }

  return (
    <div className="workspace">
      {collapsed && (
        <div className="sidebar-collapsed-rail">
          <Button variant="subtle" color="gray" size="compact-xs"
            aria-label="Show customer sidebar" title="Show customer sidebar"
            aria-expanded={false} aria-controls="customer-sidebar"
            onClick={onToggleSidebar}>
            <span className="sidebar-toggle-icon" aria-hidden="true" />
          </Button>
        </div>
      )}
      <aside id="customer-sidebar" className="customer-sidebar" aria-label="Customer sidebar"
        style={{ width }} hidden={collapsed}>
        <div className="sidebar-heading">
          <h2>Customers</h2>
          <Button variant="subtle" color="gray" size="compact-xs"
            aria-label="Hide customer sidebar" title="Hide customer sidebar"
            aria-expanded={!collapsed} aria-controls="customer-sidebar"
            onClick={onToggleSidebar}>
            <span className="sidebar-toggle-icon" aria-hidden="true" />
          </Button>
        </div>
        <div className="sidebar-content">
          <TextInput aria-label="Search customers by name, ID, or home region"
            placeholder="Search name, ID, or region" value={search}
            onChange={(event) => setSearch(event.currentTarget.value)} size="sm" />
          <Button variant="light" fullWidth size="compact-sm" onClick={() => {
            if (!registration.isPending) registration.reset();
            setRegistrationOpen(true);
          }}>Register manually</Button>
          {customers.isPending && <p className="sidebar-message" role="status"><Loader size="xs" /> Loading customers…</p>}
          {customerError && (
            <Alert color="red" title="Unable to load customers" role="alert">
              {customers.error?.message}
              <Button variant="subtle" size="compact-sm" onClick={() => void customers.refetch()}>Retry</Button>
            </Alert>
          )}
          {recent.isError && !(recent.error instanceof Unauthorized) && (
            <Alert color="red" title="Unable to refresh change counts" role="alert">
              {recent.error.message}
              <Button variant="subtle" size="compact-sm" onClick={() => void recent.refetch()}>Retry</Button>
            </Alert>
          )}
          {customers.isSuccess && !sorted.length && <p className="sidebar-message">No customers registered.</p>}
          {!!sorted.length && !visible.length && <p className="sidebar-message">No customers match your search.</p>}
          {!!visible.length && (
            <nav aria-label="Registered customers">
              <p className="sidebar-message">Observed changes · Last 7 days</p>
              <ul className="customer-list">
                {visible.map((customer) => (
                  <li key={customer.id}>
                    <a className="customer-row" href={customerHash(customer.id)}
                      aria-current={customer.id === customerId ? 'page' : undefined}>
                      <span className="customer-identity">
                        <strong>{customer.display_name}</strong>
                        {customer.id.toLowerCase() !== customer.display_name.trim().toLowerCase() && (
                          <span className="identifier">{customer.id}</span>
                        )}
                        <span className="secondary">{customer.expected_home_region}</span>
                      </span>
                      <RecentChangeCount customerId={customer.id} recent={counts} loading={recent.isPending} />
                    </a>
                  </li>
                ))}
              </ul>
            </nav>
          )}
        </div>
      </aside>
      {!collapsed && (
        <div className="sidebar-resizer" role="separator" tabIndex={0} aria-label="Resize customer sidebar"
          aria-controls="customer-sidebar" aria-orientation="vertical"
          aria-valuemin={MIN_WIDTH} aria-valuemax={MAX_WIDTH} aria-valuenow={width}
          onPointerDown={(event) => {
            if (event.button === 0) event.currentTarget.setPointerCapture(event.pointerId);
          }}
          onPointerMove={(event) => {
            const handle = event.currentTarget;
            if (handle.hasPointerCapture(event.pointerId) && handle.parentElement) {
              resize(Math.round(event.clientX - handle.parentElement.getBoundingClientRect().left));
            }
          }}
          onKeyDown={(event) => {
            const widths = new Map([
              ['ArrowLeft', width - 16], ['ArrowRight', width + 16],
              ['Home', MIN_WIDTH], ['End', MAX_WIDTH],
            ]);
            const next = widths.get(event.key);
            if (next === undefined) return;
            event.preventDefault();
            resize(next);
          }}
        />
      )}
      <div className="workspace-detail" key={customerId ?? route.page}>
        {selected ? (
          <CustomerDetail customer={selected} onUnauthorized={onUnauthorized} />
        ) : (
          <main className="dashboard">
            {route.page === 'invalid' ? (
              <Alert color="orange" title="Page not found" role="alert">
                <Button component="a" href={customersHash} variant="subtle" size="compact-sm">Go to customers</Button>
              </Alert>
            ) : !customerId ? (
              <>
                <h1>Customers</h1>
                <p>Select a customer to view its installation and history.</p>
                {customers.isSuccess && !sorted.length && (
                  <p>Customers appear after an engineer runs <code>lza init --connected</code>.
                    You can also register one manually.</p>
                )}
              </>
            ) : customers.isPending ? (
              <div className="notice" role="status"><Loader size="sm" /> Loading customer…</div>
            ) : customerError ? (
              <Alert color="red" title="Unable to look up customer" role="alert">
                <Button variant="subtle" size="compact-sm" onClick={() => void customers.refetch()}>Retry</Button>
              </Alert>
            ) : !rejected && (
              <Alert color="orange" title="Customer not found" role="alert">
                No registered customer has the ID <code>{customerId}</code>.
                <Button component="a" href={customersHash} variant="subtle" size="compact-sm">All customers</Button>
              </Alert>
            )}
          </main>
        )}
      </div>
      <Drawer opened={registrationOpen} onClose={() => setRegistrationOpen(false)} title="Register customer"
        position="right" size={480}>
        <form className="registration-form" onSubmit={registerCustomer}>
          <TextInput name="id" label="Customer ID" description="Lowercase letters, numbers, and hyphens."
            required pattern="[a-z0-9-]+" maxLength={63} />
          <TextInput name="display_name" label="Display name" required />
          <TextInput name="expected_management_account_id" label="Management account ID"
            description="Enter all 12 digits, including any leading zeros."
            inputMode="numeric" required pattern="[0-9]{12}" minLength={12} maxLength={12} />
          <TextInput name="expected_home_region" label="Home region" required
            placeholder="eu-west-1" />
          <TextInput name="expected_installer_stack_name" label="Installer stack name"
            required defaultValue="AWSAccelerator-InstallerStack" />
          {registrationError && (
            <Alert color="red" title="Unable to register customer" role="alert">
              {registrationError}
            </Alert>
          )}
          <Button type="submit" loading={registration.isPending}>Register customer</Button>
        </form>
      </Drawer>
    </div>
  );
}

type Session = { client: QueryClient };

export function Registry() {
  const [{ session, rejected }, setAuth] = useState<{ session?: Session; rejected?: boolean }>({});
  const [route, setRoute] = useState(readRoute);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const { colorScheme, toggleColorScheme } = useMantineColorScheme();

  useEffect(() => {
    const onHashChange = () => setRoute(readRoute());
    window.addEventListener('hashchange', onHashChange);
    onHashChange();
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const [checking, setChecking] = useState(true);
  const [sessionError, setSessionError] = useState('');
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    readRegistry('/api/v1/auth/session', controller.signal)
      .then(() => setAuth({ session: { client: new QueryClient() } }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted && !(error instanceof Unauthorized)) {
          setSessionError('Unable to check the current session.');
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setChecking(false);
      });
    return () => controller.abort();
  }, []);

  async function signOut() {
    setSigningOut(true);
    setSessionError('');
    try {
      await postRegistry('/api/v1/auth/logout');
      setAuth({});
    } catch (error) {
      if (error instanceof Unauthorized) setAuth({});
      else setSessionError('Unable to sign out. Try again.');
    } finally {
      setSigningOut(false);
    }
  }

  const onUnauthorized = useCallback(() => {
    setAuth((current) => current.session === session ? { rejected: true } : current);
  }, [session]);

  return (
    <>
      <header className="masthead">
        <span className="brand">LZA Workbench</span>
        {session && (
          <nav className="masthead-nav" aria-label="Main navigation">
            <Button component="a" href={customersHash} size="compact-sm"
              variant={route.page === 'customers' ? 'light' : 'subtle'}
              aria-current={route.page === 'customers' ? (route.customerId ? 'location' : 'page') : undefined}>
              Customers
            </Button>
            <Button component="a" href={workersHash} size="compact-sm"
              variant={route.page === 'workers' ? 'light' : 'subtle'}
              aria-current={route.page === 'workers' ? 'page' : undefined}>Workers</Button>
          </nav>
        )}
        <div className="masthead-actions">
          <a className="guide-link" href="/registry/README.md">Registry guide</a>
          <Button variant="default" size="compact-sm" onClick={toggleColorScheme}>
            {colorScheme === 'dark' ? 'Light mode' : 'Dark mode'}
          </Button>
          {session && (
            <>
              <span className="masthead-role">Administrator</span>
              <Button variant="subtle" size="compact-sm" loading={signingOut} onClick={() => void signOut()}>Sign out</Button>
            </>
          )}
        </div>
      </header>
      {sessionError && <Alert color="red">{sessionError}</Alert>}
      {checking ? <Loader aria-label="Checking session" /> : session ? (
        <QueryClientProvider client={session.client}>
          {route.page === 'workers' ? (
            <div className="workspace-detail">
              <Workers onUnauthorized={onUnauthorized} />
            </div>
          ) : (
            <CustomerWorkspace route={route} collapsed={sidebarCollapsed}
              onExpandSidebar={() => setSidebarCollapsed(false)}
              onToggleSidebar={() => setSidebarCollapsed((c) => !c)}
              onUnauthorized={onUnauthorized} />
          )}
        </QueryClientProvider>
      ) : <SignIn expired={rejected} onSubmit={() => {
        setSessionError('');
        setAuth({ session: { client: new QueryClient() } });
      }} />}
    </>
  );
}
