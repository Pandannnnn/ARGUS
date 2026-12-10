import { useEffect, useState } from "react";
import { useApi } from "../../shared/api/context";
import type {
  AnnotationView,
  PictureView,
  SightingView,
} from "../../shared/api/types";
import { usePoll } from "../../shared/poll";
import { Panel } from "../../shared/ui/panel";
import { Status, type Tone } from "../../shared/ui/status";

const SHOWN = 12;

const ANNOTATION_STATE: Record<string, [Tone, string]> = {
  pending: ["info", "Description pending"],
  completed: ["ok", "Described"],
  failed: ["bad", "Description failed"],
  skipped: ["muted", "Not described"],
};

/** The run's sightings, newest first: read-only, with the VLM's description and its state. */
export function SightingsPanel({ runId }: { runId: string | undefined }) {
  const request = useApi();
  const sightings = usePoll(
    () =>
      runId
        ? request<SightingView[]>("GET", `/sightings?run_id=${runId}`)
        : Promise.resolve([]),
    5000,
    `sightings-${runId ?? "none"}`,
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
      {sightings.data && list.length === 0 ? (
        <p className="supporting">
          No sightings recorded in this run yet. They appear after the
          post-flight ingest.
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
          {p
            ? `Mission frame: E ${p.east_m.toFixed(1)} m, N ${p.north_m.toFixed(1)} m, U ${p.up_m.toFixed(1)} m`
            : `Position unresolved: ${(sighting.unresolved_reason ?? "unknown").replaceAll("_", " ")}`}
        </p>
        <Description annotation={sighting.annotation} />
      </div>
    </li>
  );
}

function Description({ annotation }: { annotation: AnnotationView | null }) {
  if (!annotation)
    return <p className="supporting">No description requested.</p>;
  const [tone, text] = ANNOTATION_STATE[annotation.status] ?? [
    "muted",
    annotation.status,
  ];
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
