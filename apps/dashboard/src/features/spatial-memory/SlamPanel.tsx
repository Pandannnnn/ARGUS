import type { SlamView } from "../../shared/api/types";
import { useNow } from "../../shared/poll";
import { Panel } from "../../shared/ui/panel";
import { Status, type Tone } from "../../shared/ui/status";

/** While the mission flies, SLAM records arrive by live synchronization (#95). */
export const SLAM_LIVE_INTERVAL_MS = 2000;

const TRACKING: Record<string, [Tone, string]> = {
  initializing: ["info", "Initializing"],
  tracking: ["ok", "Tracking"],
  degraded: ["warn", "Degraded"],
  lost: ["bad", "Lost"],
  unavailable: ["bad", "Unavailable"],
};

const BREAK: Record<string, string> = {
  awaiting_alignment: "no alignment yet",
  alignment_missing: "no usable alignment",
  unaligned_session: "a new map session with no alignment",
  initializing: "SLAM initializing",
  no_poses: "no SLAM poses",
};

/** Seconds of simulation time, as the sighting cards show them. */
export function simSeconds(ns: number | null | undefined): string {
  return ns === null || ns === undefined ? "—" : `${(ns / 1e9).toFixed(1)} s`;
}

function words(code: string): string {
  return code.replaceAll("_", " ");
}

function shortId(id: string): string {
  return id.slice(0, 8);
}

/**
 * SLAM on the mission page (#167): the newest flight's tracking state, map session and resets,
 * how many of its sightings are placed, and how much of SLAM's path is drawn. Display only;
 * built from the SLAM records, alignments and sighting estimates received through live sync.
 */
export function SlamPanel({
  flights,
  updatedAt,
  polledAt,
  error,
}: {
  flights: SlamView[] | undefined;
  updatedAt: number | undefined;
  /** When ``flights`` was received, to keep "updated N s ago" true between polls. */
  polledAt: number | undefined;
  error: unknown;
}) {
  const now = useNow();
  const flight = flights?.[0];
  return (
    <Panel id="slam" title="SLAM" updatedAt={updatedAt} error={error}>
      {flights === undefined ? null : !flight ? (
        <p className="supporting">
          Not flown yet: SLAM is shown from dispatch to landing.
        </p>
      ) : (
        <FlightSlam flight={flight} now={now} polledAt={polledAt} />
      )}
      {flights && flights.length > 1 ? (
        <p className="supporting">
          {flights.length - 1} earlier flight
          {flights.length > 2 ? "s" : ""} of this mission not shown.
        </p>
      ) : null}
      <p className="supporting">
        From the SLAM records, alignments and sighting estimates received
        through live sync. Display only: it changes nothing in the flight,
        approvals, sightings or SLAM.
      </p>
    </Panel>
  );
}

function FlightSlam({
  flight,
  now,
  polledAt,
}: {
  flight: SlamView;
  now: number;
  polledAt: number | undefined;
}) {
  const age =
    flight.age_s === null
      ? null
      : Math.round(
          flight.age_s + (polledAt === undefined ? 0 : (now - polledAt) / 1000),
        );
  const stale =
    flight.freshness === "stale" ||
    (flight.freshness === "live" && age !== null && age > flight.stale_after_s);
  const [tone, label]: [Tone, string] = flight.tracking
    ? (TRACKING[flight.tracking] ?? ["muted", flight.tracking])
    : ["muted", "No SLAM data"];
  return (
    <>
      <p>
        <strong>{flight.uav_id}</strong>
        {flight.estimator ? (
          <span className="supporting">
            {" "}
            · {flight.estimator.pipeline} (
            {flight.estimator.estimator_instance_id})
          </span>
        ) : null}
      </p>
      {flight.freshness === "no_data" ? (
        <p role="status">
          <Status tone="muted">No SLAM data</Status>{" "}
          <span className="supporting">
            No SLAM record of {flight.uav_id} covers this flight
            {flight.window.ended ? "" : " yet"}.
          </span>
        </p>
      ) : (
        <>
          <p className="slam-state">
            <Status tone={tone}>{label}</Status>{" "}
            <span className="supporting">
              since t = {simSeconds(flight.tracking_since_ns)}
              {flight.native_reason ? ` · ${flight.native_reason}` : ""}
            </span>
          </p>
          {stale ? (
            <p className="stale" role="alert">
              No new SLAM data for {age} s: the SLAM adapter or the link may be
              silent. Last record at t = {simSeconds(flight.latest_record_ns)}.
            </p>
          ) : flight.freshness === "ended" ? (
            <p className="supporting">
              Flight ended at t = {simSeconds(flight.window.end_ns)}; final SLAM
              state at landing.
            </p>
          ) : (
            <p className="supporting">
              SLAM data updated {age ?? "—"} s ago (t ={" "}
              {simSeconds(flight.latest_record_ns)}).
            </p>
          )}
          <Session flight={flight} />
        </>
      )}
      <Resets flight={flight} />
      <Placement flight={flight} />
      <PathSummary flight={flight} />
    </>
  );
}

function Session({ flight }: { flight: SlamView }) {
  const session = flight.session;
  if (!session) return null;
  return (
    <p>
      Map session {session.index} of {flight.sessions.length} (
      <code>{shortId(session.map_session_id)}</code>), started
      {session.started_by === "reset" ? " by a reset" : ""} at t ={" "}
      {simSeconds(session.started_ns)} ·{" "}
      {session.aligned ? (
        <Status tone="ok">Aligned to the mission frame</Status>
      ) : (
        <Status tone="warn">Not aligned: its positions stay unresolved</Status>
      )}
    </p>
  );
}

function Resets({ flight }: { flight: SlamView }) {
  if (flight.resets.length === 0) return null;
  return (
    <>
      <h3>
        {flight.resets.length} map reset{flight.resets.length > 1 ? "s" : ""}
      </h3>
      <ul className="slam-resets" aria-label="Map resets">
        {flight.resets.map((reset) => (
          <li key={`${reset.time_ns}-${reset.map_session_id}`}>
            <Status tone="warn">
              {`Map reset at t = ${simSeconds(reset.time_ns)}`}
            </Status>{" "}
            new session <code>{shortId(reset.map_session_id)}</code> ·{" "}
            <strong>
              {reset.unplaced_sightings} sighting
              {reset.unplaced_sightings === 1 ? "" : "s"} left unplaced
            </strong>
            {reset.native_reason ? (
              <span className="supporting"> · {reset.native_reason}</span>
            ) : null}
          </li>
        ))}
      </ul>
    </>
  );
}

function Placement({ flight }: { flight: SlamView }) {
  const p = flight.placement;
  return (
    <>
      <h3>Sightings placed</h3>
      {p.sightings === 0 ? (
        <p className="supporting">No sightings in this flight yet.</p>
      ) : (
        <p>
          <strong>
            {p.placed} of {p.sightings} placed
          </strong>{" "}
          in the mission frame · {p.unplaced} unplaced
          {p.unplaced > 0
            ? `: ${Object.entries(p.reasons)
                .map(([reason, n]) => `${words(reason)} ${n}`)
                .join(", ")}`
            : ""}
        </p>
      )}
    </>
  );
}

function PathSummary({ flight }: { flight: SlamView }) {
  const path = flight.path;
  if (path.poses === 0) return null;
  return (
    <>
      <h3>Estimated path</h3>
      <p>
        {path.drawn_poses} of {path.poses} SLAM poses drawn on the route sketch
        (aligned, mission frame
        {path.downsampled ? `, ${path.points} points shown` : ""}).
      </p>
      {path.breaks.length ? (
        <ul className="slam-breaks" aria-label="Path breaks">
          {path.breaks.map((b) => (
            <li key={`${b.first_pose_ns}-${b.reason}`}>
              Break{" "}
              {b.from_ns === null
                ? "before the first drawn pose"
                : `after t = ${simSeconds(b.from_ns)}`}
              {b.to_ns === null
                ? " to the end"
                : ` until t = ${simSeconds(b.to_ns)}`}
              : {BREAK[b.reason] ?? words(b.reason)}
              {b.poses ? ` (${b.poses} poses not drawn)` : ""}
            </li>
          ))}
        </ul>
      ) : null}
    </>
  );
}
