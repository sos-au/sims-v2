import "@testing-library/jest-dom/vitest";
import { afterEach, beforeEach } from "vitest";
import { setDisplayTimeZone } from "@/lib/utils";

beforeEach(() => setDisplayTimeZone("Australia/Melbourne"));
afterEach(() => setDisplayTimeZone(null));
