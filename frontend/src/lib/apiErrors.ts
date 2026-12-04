import axios from 'axios';
import type { ValidationError } from '../api/model';

/**
 * FastAPI error responses carry a `detail` field in one of two shapes: a
 * plain string for errors the backend raised deliberately (e.g. "Image
 * format not accepted"), or a list of pydantic validation failures
 * (HTTPValidationError in the OpenAPI schema), one entry per field, when a
 * request fails schema validation before reaching route code.
 */
type ApiErrorBody = { detail?: string | ValidationError[] };

function formatDetail(detail: string | ValidationError[] | undefined, fallback: string): string {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((issue) => `${issue.loc.slice(1).join('.')}: ${issue.msg}`).join('; ');
  return fallback;
}

/**
 * Get the HTTP status code from a failed API request, if any.
 * Non-axios errors (and requests that never got a response) have none.
 */
export function apiErrorStatus(error: unknown): number | undefined {
  if (axios.isAxiosError(error)) return error.response?.status;
  return undefined;
}

/**
 * Format a human-readable message from a failed API request, e.g. to show
 * in a toast. Non-API errors (and responses without `detail`) fall back to
 * the given message.
 */
export function formatApiError(error: unknown, fallback = 'Something went wrong. Please try again.'): string {
  if (axios.isAxiosError(error))
    return formatDetail((error.response?.data as ApiErrorBody | undefined)?.detail, fallback);
  return fallback;
}
