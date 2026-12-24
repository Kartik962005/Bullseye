/** Requests from the browser go to this site, which passes them on to the market server. */
export const BACKEND = '/api/backend';

export const fetcher = async (url: string) => {
  const response = await fetch(`${BACKEND}${url}`);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data?.detail || data?.error || `Request failed: ${response.status}`);
  return data;
};
