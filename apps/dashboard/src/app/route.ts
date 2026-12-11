/** Hash routes: "#/" home, "#/missions/<id>" a mission, "#/new" a manual mission,
 * "#/setup" run setup. */
import { useEffect, useState } from "react";

export type Route =
  | { page: "home" }
  | { page: "mission"; missionId: string }
  | { page: "new" }
  | { page: "setup" };

export function parse(hash: string): Route {
  const mission = /^#\/missions\/([0-9a-f-]{36})$/i.exec(hash);
  if (mission) return { page: "mission", missionId: mission[1] };
  if (hash === "#/new") return { page: "new" };
  if (hash === "#/setup") return { page: "setup" };
  return { page: "home" };
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parse(window.location.hash));
  useEffect(() => {
    const update = () => {
      setRoute(parse(window.location.hash));
      window.scrollTo?.(0, 0);
    };
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return route;
}

export const href = {
  home: "#/",
  mission: (id: string) => `#/missions/${id}`,
  newMission: "#/new",
  setup: "#/setup",
};
