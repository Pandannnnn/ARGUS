import type { CompiledRoute } from "../../shared/api/types";

/** A top-down sketch of the zone and the compiled route (mission_enu metres; north up). */
export function RouteSketch({
  polygon,
  route,
}: {
  polygon: [number, number][];
  route: CompiledRoute | null | undefined;
}) {
  const points =
    route?.waypoints.map((w) => [w.position.east_m, w.position.north_m]) ?? [];
  const all = [...polygon, ...points];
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
        {path ? <path className="route" d={path} /> : null}
        {start ? (
          <circle
            className="launch"
            cx={start[0]}
            cy={flip(start[1])}
            r={0.8}
          />
        ) : null}
      </svg>
      <figcaption className="supporting">
        Top-down, north up, metres in the mission frame. ● launch point. Not a
        map: obstacles are not shown.
      </figcaption>
    </figure>
  );
}
