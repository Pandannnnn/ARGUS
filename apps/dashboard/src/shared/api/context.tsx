import { createContext, useContext } from "react";
import type { Request } from "./client";

export const ApiContext = createContext<Request | null>(null);

export function useApi(): Request {
  const request = useContext(ApiContext);
  if (!request) throw new Error("useApi needs an ApiContext provider");
  return request;
}
