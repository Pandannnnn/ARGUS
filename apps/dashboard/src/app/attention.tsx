/** Getting the operator's attention: tab title badge, browser notifications, optional sound. */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";

type Attention = {
  notify: (title: string, body: string, urgent?: boolean) => void;
  setAlert: (key: string, active: boolean) => void;
};

export const AttentionContext = createContext<Attention>({
  notify: () => undefined,
  setAlert: () => undefined,
});

export const useAttention = () => useContext(AttentionContext);

const SOUND_KEY = "argus.sound";

export function useAttentionState(pendingReviews: number) {
  const [alerts, setAlerts] = useState<Set<string>>(new Set());
  const [sound, setSoundState] = useState(() => readFlag(SOUND_KEY));
  const [permission, setPermission] = useState<
    NotificationPermission | "unsupported"
  >(() => ("Notification" in window ? Notification.permission : "unsupported"));
  const soundRef = useRef(sound);
  useEffect(() => {
    soundRef.current = sound;
  }, [sound]);

  useEffect(() => {
    const prefix =
      alerts.size > 0 ? "⚠ " : pendingReviews > 0 ? `(${pendingReviews}) ` : "";
    document.title = `${prefix}ARGUS`;
  }, [alerts, pendingReviews]);

  const notify = useCallback((title: string, body: string, urgent = false) => {
    if ("Notification" in window && Notification.permission === "granted") {
      try {
        const shown = new Notification(title, {
          body,
          tag: `${title}:${body}`,
        });
        shown.addEventListener("click", () => window.focus());
      } catch {
        // some browsers only allow notifications from a service worker
      }
    }
    if (urgent && soundRef.current) beep();
  }, []);

  const setAlert = useCallback((key: string, active: boolean) => {
    setAlerts((current) => {
      if (current.has(key) === active) return current;
      const next = new Set(current);
      if (active) next.add(key);
      else next.delete(key);
      return next;
    });
  }, []);

  return {
    context: { notify, setAlert },
    sound,
    setSound: (on: boolean) => {
      setSoundState(on);
      writeFlag(SOUND_KEY, on);
    },
    permission,
    requestPermission: async () => {
      if ("Notification" in window)
        setPermission(await Notification.requestPermission());
    },
  };
}

/** Notify once when a watched value changes to something that matters. */
export function useNotifyOnChange(
  value: string | undefined,
  describe: (
    value: string,
    previous: string | undefined,
  ) => [string, string, boolean] | null,
) {
  const { notify } = useAttention();
  const previous = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (value === undefined) return;
    if (previous.current !== undefined && previous.current !== value) {
      const message = describe(value, previous.current);
      if (message) notify(...message);
    }
    previous.current = value;
  }, [value, describe, notify]);
}

function beep() {
  try {
    const audio = new AudioContext();
    const tone = audio.createOscillator();
    tone.frequency.value = 880;
    tone.connect(audio.destination);
    tone.start();
    tone.stop(audio.currentTime + 0.25);
  } catch {
    // audio unavailable
  }
}

function readFlag(key: string): boolean {
  try {
    return window.localStorage.getItem(key) === "on";
  } catch {
    return false;
  }
}

function writeFlag(key: string, on: boolean) {
  try {
    window.localStorage.setItem(key, on ? "on" : "off");
  } catch {
    // ignore
  }
}
