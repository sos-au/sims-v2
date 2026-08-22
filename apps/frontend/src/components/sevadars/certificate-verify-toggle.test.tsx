import * as React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CertificateVerifyToggle } from "./certificate-verify-toggle";

const verifyMutate = vi.fn();
const unverifyMutate = vi.fn();
let verifyPending = false;
let unverifyPending = false;

vi.mock("@/lib/certificate-verification-api", () => ({
  useVerifyCertificate: () => ({
    mutate: verifyMutate,
    isPending: verifyPending,
  }),
  useUnverifyCertificate: () => ({
    mutate: unverifyMutate,
    isPending: unverifyPending,
  }),
}));

const toastSuccess = vi.fn();
const toastError = vi.fn();
vi.mock("sonner", () => ({
  toast: {
    success: (...args: unknown[]) => toastSuccess(...args),
    error: (...args: unknown[]) => toastError(...args),
  },
}));

describe("CertificateVerifyToggle", () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    verifyPending = false;
    unverifyPending = false;
  });

  it("starts in the Not Verified (unchecked) state and shows the red label", () => {
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        verified={false}
      />,
    );
    const toggle = screen.getByRole("switch");
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(screen.getByText("Not Verified")).toBeInTheDocument();
  });

  it("renders as Verified (checked) when already verified", () => {
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        verified={true}
      />,
    );
    const toggle = screen.getByRole("switch");
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("Verified")).toBeInTheDocument();
  });

  it("clicking while Not Verified calls the verify mutation with the certificate id", async () => {
    const user = userEvent.setup();
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        verified={false}
      />,
    );
    await user.click(screen.getByRole("switch"));
    expect(verifyMutate).toHaveBeenCalledWith(
      "c1",
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
    expect(unverifyMutate).not.toHaveBeenCalled();
  });

  it("clicking while Verified calls the unverify mutation with the certificate id", async () => {
    const user = userEvent.setup();
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        verified={true}
      />,
    );
    await user.click(screen.getByRole("switch"));
    expect(unverifyMutate).toHaveBeenCalledWith(
      "c1",
      expect.objectContaining({ onError: expect.any(Function) }),
    );
    expect(verifyMutate).not.toHaveBeenCalled();
  });

  it("disables the control while a mutation is pending", () => {
    verifyPending = true;
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        verified={false}
      />,
    );
    expect(screen.getByRole("switch")).toBeDisabled();
  });
});
