export class Unauthorized extends Error {}

async function responseError(response: Response): Promise<string> {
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
  return detail;
}

export async function readRegistry<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, {
    credentials: 'same-origin',
    cache: 'no-store',
    redirect: 'error',
    signal,
  });
  if (response.status === 401) throw new Unauthorized();
  if (!response.ok) throw new Error(await responseError(response));
  return response.json();
}

export async function postRegistry<T>(url: string, body?: unknown, method: 'POST' | 'PUT' | 'DELETE' = 'POST'): Promise<T> {
  const response = await fetch(url, {
    method,
    headers: {
      'X-Registry-CSRF': '1',
      'Content-Type': 'application/json',
    },
    credentials: 'same-origin',
    cache: 'no-store',
    redirect: 'error',
    body: JSON.stringify(body),
  });
  if (response.status === 401) throw new Unauthorized();
  if (!response.ok) throw new Error(await responseError(response));
  return response.status === 204 ? undefined as T : response.json();
}
