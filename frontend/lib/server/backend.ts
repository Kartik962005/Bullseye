import 'server-only';

import { getBackendBaseUrl } from '@/app/api/backend-url';

/** True while `next build` runs, when a sleeping backend must not stop the build. */
export const isBuilding = () => process.env.NEXT_PHASE === 'phase-production-build';

/** Reads one JSON answer from the backend. Throws on any failure, so a page that is already good stays up. */
export async function fromBackend<T>(path: string, init: RequestInit & { next?: { revalidate?: number | false; tags?: string[] } } = {}, timeoutMs = 25000): Promise<T> {
  const response = await fetch(`${getBackendBaseUrl()}${path}`, { ...init, signal: AbortSignal.timeout(timeoutMs) });
  if (!response.ok) throw new Error(`${path.split('?')[0]} answered ${response.status}`);
  return response.json() as Promise<T>;
}
