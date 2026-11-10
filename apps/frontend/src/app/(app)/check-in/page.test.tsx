import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import CheckInPage from "./page";

vi.mock("@/components/attendance/qr-check-in", () => ({
  QrCheckIn: () => <main>check-in</main>,
}));

describe("CheckInPage", () => {
  it("sits in the standard page frame, not a fixed full-height box", async () => {
    const ui = await CheckInPage({ searchParams: Promise.resolve({}) });
    const { container } = render(ui);
    const wrapper = container.firstElementChild as HTMLElement;
    expect(wrapper.classList.contains("page")).toBe(true);
    expect(wrapper.style.height).toBe("");
    expect(wrapper.style.padding).toBe("");
  });
});
