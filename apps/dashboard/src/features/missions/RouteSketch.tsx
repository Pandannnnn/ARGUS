import type { CompiledRoute, SurveySelection } from "../../shared/api/types";

/** A top-down sketch of the zone and the compiled route (mission_enu metres; north up). */
export function RouteSketch({
  polygon,
  route,
  survey,
}: {
  polygon: [number, number][];
  route: CompiledRoute | null | undefined;
  survey?: SurveySelection | null;
}) {
  const points =
    route?.waypoints.map((w) => [w.position.east_m, w.position.north_m]) ?? [];
  const landmark =
    survey && "landmark" in survey
      ? (survey.landmark.position_m as [number, number])
      : undefined;
  const corridor =
    survey && "corridor" in survey
      ? (survey.corridor.path_m as [number, number][])
      : [];
  const all = [
    ...polygon,
    ...points,
    ...corridor,
    ...(landmark ? [landmark] : []),
  ];
  if (all.length === 0) return null;
  const xs = all.map(([x]) => x);
  const ys = all.map(([, y]) => y);
  const pad = 2;
  const minX = Math.min(...xs) - pad;
  const maxX = Math.max(...xs) + pad;
  const minY = Math.min(...ys) - pad;
  const maxY = Math.max(...ys) + pad;
  const flip = (y: number) => maxY + minY - y; // SVG y grows downwards; north is up
  const path = points
    .map(([x, y], i) => `${i === 0 ? "M" : "L"}${x},${flip(y)}`)
    .join(" ");
  const start = points[0];
  return (
    <figure className="route-sketch">
      <svg
        viewBox={`${minX} ${minY} ${maxX - minX} ${maxY - minY}`}
        role="img"
        aria-label={`Zone outline with the compiled route of ${points.length} waypoints`}
      >
        <polygon
          className="zone"
          points={polygon.map(([x, y]) => `${x},${flip(y)}`).join(" ")}
        />
        {corridor.length ? (
          <polyline
            className="corridor"
            points={corridor.map(([x, y]) => `${x},${flip(y)}`).join(" ")}
          />
        ) : null}
        {path ? <path className="route" d={path} /> : null}
        {start ? (
          <circle
            className="launch"
            cx={start[0]}
            cy={flip(start[1])}
            r={0.8}
          />
        ) : null}
        {landmark ? (
          <rect
            className="landmark"
            x={landmark[0] - 0.7}
            y={flip(landmark[1]) - 0.7}
            width={1.4}
            height={1.4}
            transform={`rotate(45 ${landmark[0]} ${flip(landmark[1])})`}
          />
        ) : null}
      </svg>
      <figcaption className="supporting">
        Top-down, north up, metres in the mission frame. ● launch point
        {landmark ? ", ◆ landmark" : ""}
        {corridor.length ? ", wide band: corridor centre line" : ""}. Not a map:
        obstacles are not shown.
      </figcaption>
    </figure>
  );
}
