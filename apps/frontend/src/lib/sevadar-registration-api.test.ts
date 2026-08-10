import { AxiosError, AxiosHeaders } from "axios";
import { afterEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import { challengeMfa } from "@/lib/mfa-api";
import {
  registerSevadar,
  registrationErrorMessage,
} from "@/lib/sevadar-registration-api";
import type { SevadarDetail, SevadarRegister } from "@/lib/api-types";

vi.mock("@/lib/api", () => ({
  default: { post: vi.fn() },
}));

vi.mock("@/lib/mfa-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/mfa-api")>()),
  challengeMfa: vi.fn(),
}));

vi.mock("@/lib/mfa-challenge-bus", () => ({
  promptTotpCode: vi.fn(async () => "123456"),
}));

const post = vi.mocked(api.post);
const body = { first_name: "Test", centre_id: "centre-1" } as SevadarRegister;
const created = { id: "sevadar-1" } as SevadarDetail;

function stepUpDenial(): AxiosError {
  const config = { headers: new AxiosHeaders() };
  return new AxiosError("Forbidden", "ERR_BAD_REQUEST", config, null, {
    status: 403,
    statusText: "Forbidden",
    headers: {},
    config,
    data: { detail: "Requires TOTP step-up" },
  });
}

afterEach(() => {
  vi.clearAllMocks();
});

describe("registerSevadar", () => {
  it("elevates the session and retries after a step-up denial", async () => {
    post.mockRejectedValueOnce(stepUpDenial()).mockResolvedValueOnce({
      data: created,
    });

    await expect(registerSevadar(body)).resolves.toEqual(created);

    expect(post).toHaveBeenCalledTimes(2);
    expect(post).toHaveBeenNthCalledWith(1, "/api/v1/sevadars/register", body);
    expect(post).toHaveBeenNthCalledWith(2, "/api/v1/sevadars/register", body);
    expect(vi.mocked(challengeMfa)).toHaveBeenCalledWith({ code: "123456" });
  });

  it("posts once when the session already holds TOTP assurance", async () => {
    post.mockResolvedValueOnce({ data: created });

    await expect(registerSevadar(body)).resolves.toEqual(created);

    expect(post).toHaveBeenCalledTimes(1);
    expect(vi.mocked(challengeMfa)).not.toHaveBeenCalled();
  });
});

describe("registrationErrorMessage", () => {
  it("keeps an invalid TOTP code message", () => {
    expect(
      registrationErrorMessage(new Error("Invalid authenticator code")),
    ).toBe("Invalid authenticator code");
  });

  it("uses only string validation details", () => {
    const config = { headers: new AxiosHeaders() };
    const validationError = new AxiosError(
      "Validation failed",
      undefined,
      config,
      null,
      {
        status: 422,
        statusText: "Unprocessable Entity",
        headers: {},
        config,
        data: { detail: [{ msg: "Invalid value" }] },
      },
    );

    expect(registrationErrorMessage(validationError)).toBe(
      "Could not create sevadar",
    );
  });

  it("silences a cancelled TOTP prompt", () => {
    const cancelled = new Error("Prompt cancelled");
    cancelled.name = "AbortError";

    expect(registrationErrorMessage(cancelled)).toBeNull();
  });
});
