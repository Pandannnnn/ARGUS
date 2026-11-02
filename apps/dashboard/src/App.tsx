import { useEffect, useState } from "react";

type Connection = "checking" | "connected" | "unavailable";

export default function App() {
  const [connection, setConnection] = useState<Connection>("checking");

  useEffect(() => {
    let disposed = false;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => {
      controller.abort();
      if (!disposed) setConnection("unavailable");
    }, 5000);
    fetch("/api/v1/health", { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("Backend unavailable");
        const health: unknown = await response.json();
        if (
          typeof health !== "object" ||
          health === null ||
          !("status" in health) ||
          health.status !== "ok"
        ) {
          throw new Error("Invalid health response");
        }
        if (!disposed) setConnection("connected");
      })
      .catch(() => {
        if (!disposed) setConnection("unavailable");
      })
      .finally(() => window.clearTimeout(timeout));
    return () => {
      disposed = true;
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, []);

  const connectionText = {
    checking: "Checking backend connection…",
    connected: "Backend connected",
    unavailable:
      "Backend unavailable. Start the backend, then reload this page.",
  }[connection];

  return (
    <>
      <header className="app-header">
        <a className="wordmark" href="/" aria-label="ARGUS home">
          ARGUS
        </a>
        <span>Human-supervised reconnaissance</span>
      </header>
      <main>
        <h1>Mission supervision</h1>
        <p className="introduction">
          Review reconnaissance proposals and supervise approved UAV missions.
        </p>
        <p className="connection" role="status" aria-live="polite">
          {connectionText}
        </p>
        <section aria-labelledby="mission-heading">
          <h2 id="mission-heading">Missions</h2>
          <p>No mission is available for review.</p>
          <p className="supporting">
            Approval and flight controls will become available when the mission
            workflow is connected.
          </p>
        </section>
        <section aria-labelledby="fleet-heading">
          <h2 id="fleet-heading">UAV fleet</h2>
          <p>No UAV telemetry is connected.</p>
          <p className="supporting">
            Backend connectivity does not indicate flight readiness.
          </p>
        </section>
      </main>
      <footer>Agentic Reconnaissance and Guided UAV System</footer>
    </>
  );
}
