import { act, cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CentreProvider, useDisplayTimeZone } from "./centre-context";
import api from "@/lib/api";
import { formatDisplayDateTime, setDisplayTimeZone } from "@/lib/utils";

const currentUser = vi.hoisted(() => ({
  isQrOnly: false,
  isError: false,
  user: null as {
    database_centre_id: string;
    database_centre_timezone: string;
  } | null,
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    user: currentUser.user,
    isQrOnly: currentUser.isQrOnly,
    isError: currentUser.isError,
  }),
}));
vi.mock("@/lib/api", () => ({
  default: { get: vi.fn().mockResolvedValue({ data: [] }) },
}));

function Probe() {
  const zone = useDisplayTimeZone();
  return (
    <p>
      {zone} | {formatDisplayDateTime("2026-08-02T14:30:00Z")}
    </p>
  );
}

function renderProvider() {
  const client = new QueryClient();
  return render(
    <QueryClientProvider client={client}>
      <CentreProvider>
        <Probe />
      </CentreProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.stubGlobal("localStorage", {
    getItem: () => null,
    setItem: () => undefined,
  });
});

afterEach(() => {
  currentUser.isQrOnly = false;
  currentUser.isError = false;
  vi.unstubAllGlobals();
  cleanup();
  setDisplayTimeZone(null);
  vi.restoreAllMocks();
});

describe("CentreProvider display time zone", () => {
  it("sets the database centre zone before children render", () => {
    currentUser.user = {
      database_centre_id: "c1",
      database_centre_timezone: "Australia/Melbourne",
    };
    renderProvider();
    expect(
      screen.getByText("Australia/Melbourne | 03 Aug 2026, 12:30 am"),
    ).toBeInTheDocument();
  });

  it("falls back to UTC and warns once when the user has no zone yet", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    currentUser.user = null;
    renderProvider();
    expect(screen.getByText("UTC | 02 Aug 2026, 02:30 pm")).toBeInTheDocument();
    expect(warn).toHaveBeenCalledTimes(1);
  });
});

describe("CentreProvider centre request", () => {
  const settle = () => act(async () => {});
  const loadedUser = {
    database_centre_id: "c1",
    database_centre_timezone: "Australia/Melbourne",
  };

  function tree() {
    return (
      <QueryClientProvider client={client}>
        <CentreProvider>
          <Probe />
        </CentreProvider>
      </QueryClientProvider>
    );
  }
  let client: QueryClient;

  beforeEach(() => {
    client = new QueryClient();
    vi.mocked(api.get).mockClear();
  });

  it("makes no centre request while the user loads or once QR-only", async () => {
    currentUser.user = null;
    const view = render(tree());
    await settle();
    expect(api.get).not.toHaveBeenCalled();

    currentUser.user = loadedUser;
    currentUser.isQrOnly = true;
    view.rerender(tree());
    await settle();
    expect(api.get).not.toHaveBeenCalled();
  });

  it("requests centres once for a normal user", async () => {
    currentUser.user = loadedUser;
    render(tree());
    await settle();
    expect(api.get).toHaveBeenCalledTimes(1);
    expect(api.get).toHaveBeenCalledWith("/api/v1/centres");
  });
});
