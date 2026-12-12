import { useEffect, useState } from "react";
import { useApi } from "../../shared/api/context";
import type {
  AnnotationView,
  PictureView,
  SightingView,
  SyncStreamView,
} from "../../shared/api/types";
import { BACKGROUND_INTERVAL_MS, usePoll } from "../../shared/poll";
import { Panel } from "../../shared/ui/panel";
import { Status, type Tone } from "../../shared/ui/status";

const SHOWN = 12;
/** While the run is active, sightings arrive by live synchronization (#95). */
const LIVE_INTERVAL_MS = 5000;

const ANNOTATION_STATE: Record<string, [Tone, string]> = {
  pending: ["info", "Description pending"],
  completed: ["ok", "Described"],
  failed: ["bad", "Description failed"],
  skipped: ["muted", "Not described"],
};

/**
 * The run's sightings, newest first: read-only, with the VLM's description and its state
 * (in flight, or after landing for a sighting the model had no time for in flight, #162).
 * Refreshed every 5 s while the run is active (live synchronization, #95), with the
 * executors' journal streams: how far they have arrived, what waits and what the vehicle
 * refused (buffer full).
 */
export function SightingsPanel({
  runId,
  active = false,
}: {
  runId: string | undefined;
  active?: boolean;
}) {
  const request = useApi();
  const interval = active ? LIVE_INTERVAL_MS : BACKGROUND_INTERVAL_MS;
  const sightings = usePoll(
    () =>
      runId
        ? request<SightingView[]>("GET", `/sightings?run_id=${runId}`)
        : Promise.resolve([]),
    interval,
    `sightings-${runId ?? "none"}`,
  );
  const streams = usePoll(
    () =>
      runId
        ? request<SyncStreamView[]>("GET", `/sync?run_id=${runId}`)
        : Promise.resolve([]),
    interval,
    `sync-${runId ?? "none"}`,
  );
  const list = sightings.data ?? [];
  return (
    <Panel
      id="sightings"
      title={`Sightings${sightings.data ? ` (${list.length})` : ""}`}
      updatedAt={sightings.updatedAt}
      error={sightings.error}
    >
      <p className="supporting">
        Descriptions come from a development model that is not admitted. They
        are not evidence and are not used for any decision.
      </p>
      {(streams.data ?? []).map((stream) => (
        <SyncLine key={stream.stream_id} stream={stream} />
      ))}
      {sightings.data && list.length === 0 ? (
        <p className="supporting">
          No sightings recorded in this run yet. They arrive during the flight
          by live synchronization, or after it by the post-flight ingest.
        </p>
      ) : (
        <ul className="sightings">
          {list.slice(0, SHOWN).map((sighting) => (
            <Sighting key={sighting.observation_id} sighting={sighting} />
          ))}
        </ul>
      )}
      {list.length > SHOWN ? (
        <p className="supporting">
          {list.length - SHOWN} older sighting(s) not shown.
        </p>
      ) : null}
    </Panel>
  );
}

function SyncLine({ stream }: { stream: SyncStreamView }) {
  const waiting = Object.values(stream.waiting).reduce((a, b) => a + b, 0);
  const refused = stream.vehicle_refusals.buffer_full ?? 0;
  const journal = stream.journal as {
    used_bytes?: number;
    limit_bytes?: number;
  } | null;
  const used =
    journal?.used_bytes !== undefined && journal.limit_bytes
      ? ` · vehicle buffer ${((100 * journal.used_bytes) / journal.limit_bytes).toFixed(1)} % of ${(journal.limit_bytes / 1024 ** 3).toFixed(1)} GB`
      : "";
  return (
    <p className="supporting" data-testid="sync-line">
      Live sync from {stream.uav_id}: received through entry{" "}
      {stream.acked_through}
      {waiting ? ` · ${waiting} waiting` : ""}
      {used}
      {refused ? (
        <>
          {" "}
          · <Status tone="bad">{`${refused} refused: buffer full`}</Status>
        </>
      ) : null}
    </p>
  );
}

function Sighting({ sighting }: { sighting: SightingView }) {
  const p = sighting.position_enu_m;
  return (
    <li>
      {/* Keyed by its view: a crop bound after the flight replaces the frame. */}
      <Picture
        key={`${sighting.observation_id}-${sighting.picture}`}
        observationId={sighting.observation_id}
        view={sighting.picture}
      />
      <div>
        <p>
          <strong>t = {(sighting.capture_time_ns / 1e9).toFixed(1)} s</strong>{" "}
          <span className="supporting">
            {sighting.uav_id} · detector confidence{" "}
            {sighting.confidence.toFixed(2)}
          </span>
        </p>
        <p>
          {p ? (
            `Mission frame: E ${p.east_m.toFixed(1)} m, N ${p.north_m.toFixed(1)} m, U ${p.up_m.toFixed(1)} m`
          ) : sighting.depth === "pending" ? (
            <Status tone="info">Depth pending</Status>
          ) : (
            `Position unresolved: ${(sighting.unresolved_reason ?? "unknown").replaceAll("_", " ")}`
          )}
        </p>
        <Description annotation={sighting.annotation} />
      </div>
    </li>
  );
}

function Description({ annotation }: { annotation: AnnotationView | null }) {
  if (!annotation)
    return <p className="supporting">No description requested.</p>;
  const [tone, state] = ANNOTATION_STATE[annotation.status] ?? [
    "muted",
    annotation.status,
  ];
  // #162: a first sighting without an in-flight description is described after landing,
  // on the picture taken in flight.
  const text =
    annotation.kind === "after_landing" ? `${state} after landing` : state;
  const answer = annotation.answer as Record<string, unknown> | null;
  return (
    <p>
      <Status tone={tone}>{text}</Status>
      {annotation.reason ? (
        <span className="supporting">
          {" "}
          ({annotation.reason.replaceAll("_", " ")})
        </span>
      ) : null}
      {answer ? (
        <>
          {" "}
          Person: {String(answer.person)}; on: {String(answer.support)}. “
          {String(answer.description)}”
        </>
      ) : null}{" "}
      <span className="model-label">{annotation.model_label}</span>
    </p>
  );
}

function Picture({
  observationId,
  view,
}: {
  observationId: string;
  view: SightingView["picture"];
}) {
  const request = useApi();
  const [source, setSource] = useState<string>();
  useEffect(() => {
    let current = true;
    request<PictureView>("GET", `/sightings/${observationId}/picture`)
      .then((picture) => {
        if (current)
          setSource(`data:${picture.media_type};base64,${picture.data_base64}`);
      })
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, [observationId, request]);
  const alt =
    view === "crop"
      ? "The crop the model described"
      : "The camera frame of the sighting";
  return source ? (
    <img className="sighting-picture" src={source} alt={alt} />
  ) : (
    <div className="sighting-picture" aria-hidden="true" />
  );
}
