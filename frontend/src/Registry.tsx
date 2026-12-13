import { Alert, Button, Drawer, Loader, PasswordInput } from '@mantine/core';
import { QueryClient, QueryClientProvider, skipToken, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { InstallationTable, ObservedChangesList } from './InstallationTable';
import type { operations, paths } from './api.generated';

type Installations = paths['/api/v1/installations']['get']['responses'][200]['content']['application/json'];
type RecentChanges = operations['list_changes']['responses'][200]['content']['application/json'];
type InstallationChanges = operations['list_installation_changes']['responses'][200]['content']['application/json'];

const RECENT_CHANGES_WINDOW = 7 * 24 * 60 * 60 * 1000;
const CHANGE_PAGE_SIZE = 50;
const registryQueryOptions = { retry: false, refetchOnWindowFocus: false } as const;

class Unauthorized extends Error {}

async function readRegistry<T>(url: string, token: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, {
    headers: { Authorization: `Bearer ${token}` },
    credentials: 'omit',
    cache: 'no-store',
    redirect: 'error',
    signal,
  });
  if (response.status === 401) throw new Unauthorized();
  if (!response.ok) throw new Error(`Registry request failed (HTTP ${response.status}).`);
  return response.json();
}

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

function Installations({ token, onSignIn }: { token: string; onSignIn: (token: string) => void }) {
  const queryClient = useQueryClient();
  const [history, setHistory] = useState<{ installation: Installations[number]; offset: number }>();
  const query = useQuery({
    ...registryQueryOptions,
    queryKey: ['installations'],
    queryFn: ({ signal }) => readRegistry<Installations>('/api/v1/installations', token, signal),
  });
  const recent = useQuery({
    ...registryQueryOptions,
    queryKey: ['recent-changes'],
    queryFn: ({ signal }) => {
      const since = new Date(Date.now() - RECENT_CHANGES_WINDOW).toISOString();
      const params = new URLSearchParams({ since, limit: '200' });
      return readRegistry<RecentChanges>(`/api/v1/changes?${params}`, token, signal);
    },
  });
  const historyQuery = useQuery({
    ...registryQueryOptions,
    queryKey: ['installation-changes', history?.installation.id, history?.offset],
    queryFn: history ? ({ signal }) => {
      const params = new URLSearchParams({ limit: String(CHANGE_PAGE_SIZE), offset: String(history.offset) });
      const id = encodeURIComponent(history.installation.id);
      return readRegistry<InstallationChanges>(`/api/v1/installations/${id}/changes?${params}`, token, signal);
    } : skipToken,
  });
  const rejected = [query.error, recent.error, historyQuery.error].some((error) => error instanceof Unauthorized);
  useEffect(() => {
    if (rejected) return;
    const timer = window.setInterval(() => {
      void queryClient.refetchQueries({ type: 'active' }, { cancelRefetch: false });
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [queryClient, rejected]);

  if (rejected) return <SignIn rejected onSubmit={onSignIn} />;
  const page = historyQuery.data;
  const paginated = Boolean(history?.offset || (page && page.total > CHANGE_PAGE_SIZE));
  return (
    <main className="dashboard">
      <div className="page-heading">
        <div>
          <h1>Customer installations</h1>
          <p>Deployment status and AWS observations across the registry.</p>
        </div>
        {query.data && <span className="refresh-note">Refreshes every minute</span>}
      </div>
      {query.isPending && <div className="notice" role="status"><Loader size="sm" /> Loading installations…</div>}
      {query.isError && (
        <Alert color="red" title="Unable to load installations" role="alert" mb="md">
          Check that the registry service is running.
          <Button variant="subtle" size="compact-sm" ml="sm" onClick={() => void query.refetch()}>Retry</Button>
        </Alert>
      )}
      {recent.isError && (
        <Alert color="red" title="Unable to load recent changes" role="alert" mb="md">
          Check that the registry service is running.
          <Button variant="subtle" size="compact-sm" ml="sm" onClick={() => void recent.refetch()}>Retry</Button>
        </Alert>
      )}
      {query.data && (
        <InstallationTable installations={query.data} changes={recent.data}
          onOpenChanges={(installation) => setHistory({ installation, offset: 0 })} />
      )}
      <Drawer opened={history !== undefined} onClose={() => setHistory(undefined)} title="Observed changes"
        position="right" size={620} closeButtonProps={{ 'aria-label': 'Close observed changes' }}>
        {history && (
          <>
            <h2 className="changes-drawer-heading">{history.installation.customer_name} · {history.installation.id}</h2>
            <p className="changes-note">
              Changes are detected from published snapshots. They appear when the next snapshot is published, and the exact time and cause are unknown.
            </p>
            {historyQuery.isPending && <div className="notice" role="status"><Loader size="sm" /> Loading observed changes…</div>}
            {historyQuery.isError && (
              <Alert color="red" title="Unable to load observed changes" role="alert">
                Check that the registry service is running.
                <Button variant="subtle" size="compact-sm" ml="sm" onClick={() => void historyQuery.refetch()}>Retry</Button>
              </Alert>
            )}
            {page && <ObservedChangesList changes={page.items} />}
            {((page && page.total > 0) || paginated) && (
              <div className="changes-pagination">
                <span>{page && `${history.offset + 1}–${history.offset + page.items.length} of ${page.total} changes`}</span>
                {paginated && (
                  <div>
                    <Button variant="default" size="compact-sm" disabled={history.offset === 0}
                      onClick={() => setHistory({ ...history, offset: history.offset - CHANGE_PAGE_SIZE })}>Previous</Button>
                    <Button variant="default" size="compact-sm" disabled={!page || history.offset + CHANGE_PAGE_SIZE >= page.total}
                      onClick={() => setHistory({ ...history, offset: history.offset + CHANGE_PAGE_SIZE })}>Next</Button>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </Drawer>
    </main>
  );
}

export function Registry() {
  const [session, setSession] = useState<{ token: string; client: QueryClient; revision: number }>();
  function signIn(token: string) {
    setSession({ token, client: new QueryClient(), revision: (session?.revision ?? 0) + 1 });
  }
  return (
    <>
      <header className="masthead">
        <div className="brand-mark" aria-hidden="true"><i /><i /><i /></div>
        <span>LZA Registry</span>
        <a href="/registry/README.md">Registry guide</a>
      </header>
      {session ? (
        <QueryClientProvider key={session.revision} client={session.client}>
          <Installations token={session.token} onSignIn={signIn} />
        </QueryClientProvider>
      ) : <SignIn onSubmit={signIn} />}
    </>
  );
}
