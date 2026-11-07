/** Low-rate polling with explicit freshness: data is never invented or silently frozen. */
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

export const BACKGROUND_INTERVAL_MS = 15_000;

export interface Polled<T> {
  data: T | undefined;
  error: unknown;
  /** When `data` was last received (ms since epoch). */
  updatedAt: number | undefined;
  refresh: () => Promise<void>;
}

type State<T> = { key: string; data?: T; error?: unknown; updatedAt?: number };

/**
 * Poll `load` every `intervalMs` (at least 15 s while the tab is hidden). `key` names the
 * subject (a run, a mission): when it changes, the previous subject's data is never shown.
 */
export function usePoll<T>(
  load: () => Promise<T>,
  intervalMs: number,
  key: string,
): Polled<T> {
  const [state, setState] = useState<State<T>>({ key });
  const loadRef = useRef(load);
  const keyRef = useRef(key);
  useLayoutEffect(() => {
    loadRef.current = load;
    keyRef.current = key;
  });

  const refresh = useCallback(async () => {
    const subject = keyRef.current;
    try {
      const data = await loadRef.current();
      setState({ key: subject, data, updatedAt: Date.now() });
    } catch (error) {
      setState((previous) =>
        previous.key === subject
          ? { ...previous, error }
          : { key: subject, error },
      );
    }
  }, []);

  useEffect(() => {
    let timer: number | undefined;
    let stopped = false;
    const tick = async () => {
      if (keyRef.current !== key) return;
      await refresh();
      if (stopped) return;
      const hidden = document.visibilityState === "hidden";
      timer = window.setTimeout(
        tick,
        hidden ? Math.max(intervalMs, BACKGROUND_INTERVAL_MS) : intervalMs,
      );
    };
    void tick();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [key, intervalMs, refresh]);

  const current = state.key === key ? state : { key };
  return {
    data: current.data,
    error: current.error,
    updatedAt: current.updatedAt,
    refresh,
  };
}

/** Re-render every second so "updated N s ago" stays true. */
export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);
  return now;
}
