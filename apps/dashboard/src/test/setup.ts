import * as matchers from "@testing-library/jest-dom/matchers";
import { cleanup } from "@testing-library/react";
import { afterEach, expect, vi } from "vitest";

expect.extend(matchers);

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  window.location.hash = "";
  vi.unstubAllGlobals();
});
window.scrollTo = () => undefined;
