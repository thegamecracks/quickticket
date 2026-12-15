import axios, { type AxiosRequestConfig } from 'axios';

export const API_URL = import.meta.env['PUBLIC_API_URL'] ?? '';

export const api = axios.create({
  baseURL: API_URL,
  headers: { 'Content-Type': 'application/json' },
  xsrfCookieName: 'csrftoken',
  xsrfHeaderName: 'x-csrftoken',
  // axios only attaches the XSRF header to same-origin requests by default;
  // the dev SPA is cross-origin (5173 -> 8000), so opt in explicitly or
  // every POST/PATCH fails the backend's double-submit CSRF check with 403.
  withXSRFToken: true,
});

// attach access token to each request
api.interceptors.request.use((config) => {
  config.withCredentials = true;
  return config;
});

// Mutator for orval-generated code (orval.config.ts override.mutator).
// Generated functions pass spec paths like '/api/events' and expect the
// response data, not the AxiosResponse envelope. PUBLIC_API_URL may already
// route to the API root (.../api) — drop the duplicate prefix when it does.
export function specApi<T>(config: AxiosRequestConfig): Promise<T> {
  const url = API_URL.endsWith('/api') ? config.url?.replace(/^\/api/, '') : config.url;
  return api<T>({ ...config, url }).then((res) => res.data);
}
