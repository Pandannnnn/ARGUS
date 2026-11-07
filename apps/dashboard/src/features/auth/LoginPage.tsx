import { useState, type FormEvent } from "react";
import { createClient, describeError } from "../../shared/api/client";
import type { LoginResponse } from "../../shared/api/types";
import type { Session } from "./session";

export function LoginPage({
  notice,
  onSignedIn,
}: {
  notice?: string;
  onSignedIn: (session: Session) => void;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      const request = createClient(null, () => undefined);
      const reply = await request<LoginResponse>("POST", "/auth/login", {
        username: username.trim(),
        password,
      });
      if (reply.principal.kind !== "operator") {
        setError("Only operators can use the console.");
        return;
      }
      onSignedIn({ token: reply.token, name: reply.name });
    } catch (failure) {
      setError(describeError(failure));
    } finally {
      setBusy(false);
      setPassword("");
    }
  }

  return (
    <main className="login">
      <h1>Sign in</h1>
      <p className="supporting">
        Operator console for human-supervised reconnaissance. Every action is
        checked by the ARGUS backend.
      </p>
      {notice ? (
        <p className="notice" role="status">
          {notice}
        </p>
      ) : null}
      <form onSubmit={submit} className="stack">
        <label>
          Username
          <input
            name="username"
            autoComplete="username"
            required
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
        </label>
        <label>
          Password
          <input
            name="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
        {error ? (
          <p className="error" role="alert">
            {error}
          </p>
        ) : null}
        <button type="submit" className="primary" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </main>
  );
}
