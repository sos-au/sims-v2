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

const mocks = vi.hoisted(() => ({
  feedbackSuccess: vi.fn(),
  feedbackError: vi.fn(),
}));
const { feedbackSuccess, feedbackError } = mocks;
vi.mock("@/lib/feedback", () => ({
  feedback: {
    success: mocks.feedbackSuccess,
    error: mocks.feedbackError,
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
        certificateName="Working With Children Check"
        verified={false}
        canWrite
      />,
    );
    const toggle = screen.getByRole("switch");
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(toggle).toHaveAccessibleName(
      "Working With Children Check: not verified, click to mark as verified",
    );
    expect(screen.getByText("Not Verified")).toBeInTheDocument();
  });

  it("renders as Verified (checked) when already verified", () => {
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        certificateName="Working With Children Check"
        verified={true}
        canWrite
      />,
    );
    const toggle = screen.getByRole("switch");
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("Verified")).toBeInTheDocument();
  });

  it("clicking while Not Verified calls the verify mutation with the certificate id", async () => {
    const user = userEvent.setup({ delay: null });
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        certificateName="Working With Children Check"
        verified={false}
        canWrite
      />,
    );
    await user.click(screen.getByRole("switch"));
    expect(verifyMutate).toHaveBeenCalledWith(
      "c1",
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
    expect(unverifyMutate).not.toHaveBeenCalled();
  });

  it("shows feedback from verify mutation callbacks", async () => {
    const user = userEvent.setup({ delay: null });
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        certificateName="Working With Children Check"
        verified={false}
        canWrite
      />,
    );
    await user.click(screen.getByRole("switch"));
    const [, options] = verifyMutate.mock.calls[0];

    options.onSuccess();
    expect(feedbackSuccess).toHaveBeenCalledWith(
      "Certificate marked as verified",
    );
    options.onError();
    expect(feedbackError).toHaveBeenCalledWith("Could not update verification");
  });

  it("clicking while Verified calls the unverify mutation with the certificate id", async () => {
    const user = userEvent.setup({ delay: null });
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        certificateName="Working With Children Check"
        verified={true}
        canWrite
      />,
    );
    await user.click(screen.getByRole("switch"));
    expect(unverifyMutate).toHaveBeenCalledWith(
      "c1",
      expect.objectContaining({ onError: expect.any(Function) }),
    );
    expect(verifyMutate).not.toHaveBeenCalled();
  });

  it("shows feedback when unverify fails", async () => {
    const user = userEvent.setup({ delay: null });
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        certificateName="Working With Children Check"
        verified={true}
        canWrite
      />,
    );
    await user.click(screen.getByRole("switch"));
    const [, options] = unverifyMutate.mock.calls[0];

    options.onError();
    expect(feedbackError).toHaveBeenCalledWith("Could not update verification");
  });

  it("disables the control while a mutation is pending", () => {
    verifyPending = true;
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        certificateName="Working With Children Check"
        verified={false}
        canWrite
      />,
    );
    expect(screen.getByRole("switch")).toBeDisabled();
  });

  it("disables the control without sevadar write access", () => {
    render(
      <CertificateVerifyToggle
        sevadarId="sd1"
        certificateId="c1"
        certificateName="Working With Children Check"
        verified={false}
        canWrite={false}
      />,
    );
    const toggle = screen.getByRole("switch");
    expect(toggle).toBeDisabled();
    expect(toggle).toHaveAccessibleName(
      "Working With Children Check: not verified, read only",
    );
  });
});
