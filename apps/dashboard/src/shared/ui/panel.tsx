import type { ReactNode } from "react";
import { describeError } from "../api/client";
import { useNow } from "../poll";

export function ago(timestamp: number | undefined, now: number): string {
  if (timestamp === undefined) return "never";
  const seconds = Math.max(0, Math.round((now - timestamp) / 1000));
  if (seconds < 60) return `${seconds} s ago`;
  const minutes = Math.round(seconds / 60);
  return minutes < 60
    ? `${minutes} min ago`
    : `${Math.round(minutes / 60)} h ago`;
}

export function clock(timestamp: number | string | undefined | null): string {
  if (timestamp === undefined || timestamp === null) return "—";
  return new Date(timestamp).toLocaleTimeString([], { hour12: false });
}

/** A titled section that always says how fresh its data is, and says so when it is not. */
export function Panel({
  id,
  title,
  updatedAt,
  error,
  actions,
  children,
}: {
  id: string;
  title: string;
  updatedAt?: number;
  error?: unknown;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const now = useNow();
  return (
    <section className="panel" aria-labelledby={`${id}-title`}>
      <header className="panel-header">
        <h2 id={`${id}-title`}>{title}</h2>
        <span className="freshness" aria-live="off">
          {updatedAt === undefined && !error
            ? "Loading…"
            : `Updated ${ago(updatedAt, now)}`}
        </span>
        {actions ? <div className="panel-actions">{actions}</div> : null}
      </header>
      {error ? (
        <p className="stale" role="alert">
          {describeError(error)}
          {updatedAt !== undefined ? ` Last data: ${clock(updatedAt)}.` : ""}
        </p>
      ) : null}
      {children}
    </section>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p className="error" role="alert">
      {describeError(error)}
    </p>
  );
}
