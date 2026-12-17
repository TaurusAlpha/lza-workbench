export class Unauthorized extends Error {}

async function responseError(response: Response, token: string): Promise<string> {
  let detail = `Registry request failed (HTTP ${response.status}).`;
  const text = await response.text();
  if (text) {
    try {
      const body: unknown = JSON.parse(text);
      if (typeof body === 'object' && body !== null && 'detail' in body) {
        const value = body.detail;
        if (typeof value === 'string') detail = value;
      }
    } catch (error) {
      if (!(error instanceof SyntaxError)) throw error;
    }
  }
  return detail.replaceAll(token, '[redacted]');
}

export async function readRegistry<T>(url: string, token: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, {
    headers: { Authorization: `Bearer ${token}` },
    credentials: 'omit',
    cache: 'no-store',
    redirect: 'error',
    signal,
  });
  if (response.status === 401) throw new Unauthorized();
  if (!response.ok) throw new Error(await responseError(response, token));
  return response.json();
}

export async function postRegistry<T>(url: string, token: string, body?: unknown, method: 'POST' | 'PUT' | 'DELETE' = 'POST'): Promise<T> {
  const response = await fetch(url, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    credentials: 'omit',
    cache: 'no-store',
    redirect: 'error',
    body: JSON.stringify(body),
  });
  if (response.status === 401) throw new Unauthorized();
  if (!response.ok) throw new Error(await responseError(response, token));
  return response.json();
}
