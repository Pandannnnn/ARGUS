import { useEffect, useState } from "react";
import { href } from "../../app/route";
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
 * One mission's sightings, newest first (#165): those its drone captured between dispatch and
 * landing, as the backend matches them (`/sightings?mission_id=`). Read-only, with the VLM's
 * description and its state (in flight, or after landing for a sighting the model had no
 * time for in flight, #162). Refreshed every 5 s while the mission's run is active (live
 * synchronization, #95), with the journal stream of each of the mission's UAVs: how far it
 * has arrived, what waits and what the vehicle refused (buffer full).
 */
export function SightingsPanel({
  missionId,
  runId,
  uavIds,
  dispatched,
  active = false,
}: {
  missionId: string;
  runId: string;
  /** The UAVs of the mission's executions: whose sync line is shown. */
  uavIds: string[];
  /** Whether the mission was ever dispatched. */
  dispatched: boolean;
  active?: boolean;
}) {
  const request = useApi();
  const interval = active ? LIVE_INTERVAL_MS : BACKGROUND_INTERVAL_MS;
  const sightings = usePoll(
    () => request<SightingView[]>("GET", `/sightings?mission_id=${missionId}`),
    interval,
    `sightings-${missionId}`,
  );
  const streams = usePoll(
    () => request<SyncStreamView[]>("GET", `/sync?run_id=${runId}`),
    interval,
    `sync-${runId}`,
  );
  const list = sightings.data ?? [];
  const mine = (streams.data ?? []).filter((s) => uavIds.includes(s.uav_id));
  return (
    <Panel
      id="sightings"
      title={`Sightings${sightings.data ? ` (${list.length})` : ""}`}
      updatedAt={sightings.updatedAt}
      error={sightings.error}
    >
      <p className="supporting">
        What this mission's drone saw between dispatch and landing. Descriptions
        come from a development model that is not admitted. They are not
        evidence and are not used for any decision.
      </p>
      {mine.map((stream) => (
        <SyncLine key={stream.stream_id} stream={stream} />
      ))}
      {sightings.data && list.length === 0 ? (
        <p className="supporting">
          {dispatched
            ? "No sightings from this mission's flight yet. They arrive during the flight by live synchronization, or after it by the post-flight ingest."
            : "Not flown yet. Sightings appear here once the mission is dispatched and its drone sees something."}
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

/**
 * The home page's line for the selected run (#165): how many sightings it has, with a link
 * to the mission page that lists them (the flying mission, else the latest flown one). Only
 * the count is shown here, so the home page stays light during a flight.
 */
export function SightingsSummary({
  runId,
  mission,
}: {
  runId: string | undefined;
  /** The active or latest flown mission of the run, if any. */
  mission:
    { mission_id: string; objective: string; flying: boolean } | undefined;
}) {
  const request = useApi();
  const sightings = usePoll(
    () =>
      runId
        ? request<SightingView[]>("GET", `/sightings?run_id=${runId}`)
        : Promise.resolve([]),
    BACKGROUND_INTERVAL_MS,
    `sightings-count-${runId ?? "none"}`,
  );
  if (!runId || !sightings.data) return null;
  const count = sightings.data.length;
  return (
    <p className="sightings-summary" data-testid="sightings-summary">
      <strong>
        {count} sighting{count === 1 ? "" : "s"}
      </strong>{" "}
      in this run · each mission's page lists what its drone saw.{" "}
      {mission ? (
        <a href={href.mission(mission.mission_id)}>
          {mission.flying ? "Flying now" : "Latest mission"}:{" "}
          {mission.objective}
        </a>
      ) : (
        <span className="supporting">No mission has flown in it yet.</span>
      )}
    </p>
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
