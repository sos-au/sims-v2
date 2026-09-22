import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Toaster } from "@/components/ui/sonner";

const mocks = vi.hoisted(() => ({
  props: null as Record<string, unknown> | null,
}));

vi.mock("next-themes", () => ({
  useTheme: () => ({ theme: "light" }),
}));

vi.mock("sonner", () => ({
  Toaster: (props: Record<string, unknown>) => {
    mocks.props = props;
    return <div data-testid="sonner-mock" />;
  },
}));

describe("Toaster", () => {
  beforeEach(() => {
    mocks.props = null;
  });

  it("provides durable project defaults and accessibility labels", () => {
    render(<Toaster />);

    expect(screen.getByTestId("sonner-mock")).toBeInTheDocument();
    expect(mocks.props).toMatchObject({
      position: "bottom-right",
      duration: 6000,
      visibleToasts: 4,
      expand: false,
      closeButton: true,
      containerAriaLabel: "Notifications",
    });
    expect(mocks.props?.toastOptions).toMatchObject({
      closeButton: true,
      closeButtonAriaLabel: "Dismiss notification",
      classNames: { toast: "cn-toast" },
    });
  });
});
