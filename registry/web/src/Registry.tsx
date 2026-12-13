import { Alert, Button, Loader, PasswordInput } from '@mantine/core';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { InstallationTable } from './InstallationTable';
import type { paths } from './api.generated';

type Installations = paths['/api/v1/installations']['get']['responses'][200]['content']['application/json'];

class Unauthorized extends Error {}

async function loadInstallations(token: string, signal: AbortSignal): Promise<Installations> {
  const response = await fetch('/api/v1/installations', {
    headers: { Authorization: `Bearer ${token}` },
    credentials: 'omit',
    cache: 'no-store',
    redirect: 'error',
    signal,
  });
  if (response.status === 401) throw new Unauthorized();
  if (!response.ok) throw new Error('Unable to load installations.');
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
  const query = useQuery({
    queryKey: ['installations'],
    queryFn: ({ signal }) => loadInstallations(token, signal),
    retry: false,
    refetchInterval: (query) => query.state.error instanceof Unauthorized ? false : 60_000,
    refetchIntervalInBackground: true,
    refetchOnWindowFocus: false,
  });
  if (query.error instanceof Unauthorized) return <SignIn rejected onSubmit={onSignIn} />;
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
      {query.data && <InstallationTable installations={query.data} />}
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
