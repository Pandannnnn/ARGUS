/** The only way the dashboard talks to the backend. The backend decides every permission. */
import type { RejectionResult } from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly reason: string;
  readonly result: Partial<RejectionResult>;

  constructor(status: number, result: Partial<RejectionResult>) {
    super(result.detail ?? `Request failed (HTTP ${status})`);
    this.status = status;
    this.reason = result.reason ?? "unknown";
    this.result = result;
  }
}

/** The backend could not be reached at all (as opposed to refusing a request). */
export class ConnectionError extends Error {}

export type Method = "GET" | "POST" | "PUT";

export type Request = <T>(
  method: Method,
  path: string,
  body?: unknown,
) => Promise<T>;

export function createClient(
  token: string | null,
  onUnauthorized: () => void,
): Request {
  return async function request<T>(
    method: Method,
    path: string,
    body?: unknown,
  ): Promise<T> {
    const headers: Record<string, string> = {};
    if (token) headers.Authorization = `Bearer ${token}`;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const init: RequestInit = { method, headers };
    if (body !== undefined) init.body = JSON.stringify(body);
    let response: Response;
    try {
      response = await fetch(`/api/v1${path}`, init);
    } catch {
      throw new ConnectionError("The backend cannot be reached");
    }
    const text = await response.text();
    const parsed: unknown = text ? safeJson(text) : null;
    if (!response.ok) {
      if (response.status === 401 && token) onUnauthorized();
      const result =
        parsed && typeof parsed === "object"
          ? (parsed as Partial<RejectionResult>)
          : {};
      throw new ApiError(response.status, result);
    }
    return parsed as T;
  };
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

/** A sentence for the operator: the backend's own reason, never a guess. */
export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.reason === "stale_revision") {
      const now = error.result.actual_revision;
      return `This mission changed since you opened it${now ? ` (now revision ${now})` : ""}. Reload it before acting.`;
    }
    return error.message;
  }
  if (error instanceof ConnectionError)
    return "The backend cannot be reached. Showing the last data received.";
  return error instanceof Error ? error.message : "Something went wrong.";
}
