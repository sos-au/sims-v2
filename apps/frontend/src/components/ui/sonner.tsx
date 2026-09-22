"use client";

import { useTheme } from "next-themes";
import { Toaster as Sonner, type ToasterProps } from "sonner";
import {
  CircleCheckIcon,
  InfoIcon,
  TriangleAlertIcon,
  OctagonXIcon,
  Loader2Icon,
} from "lucide-react";

const Toaster = ({ ...props }: ToasterProps) => {
  const { theme = "system" } = useTheme();
  const toastOptions = props.toastOptions ?? {};
  const classNames = toastOptions.classNames ?? {};

  return (
    <Sonner
      {...props}
      theme={props.theme ?? (theme as ToasterProps["theme"])}
      className={["toaster", "group", props.className]
        .filter(Boolean)
        .join(" ")}
      position={props.position ?? "bottom-right"}
      duration={props.duration ?? 6_000}
      visibleToasts={props.visibleToasts ?? 4}
      expand={props.expand ?? false}
      closeButton={props.closeButton ?? true}
      mobileOffset={props.mobileOffset ?? "16px"}
      containerAriaLabel={props.containerAriaLabel ?? "Notifications"}
      icons={{
        success: <CircleCheckIcon className="size-4" aria-hidden="true" />,
        info: <InfoIcon className="size-4" aria-hidden="true" />,
        warning: <TriangleAlertIcon className="size-4" aria-hidden="true" />,
        error: <OctagonXIcon className="size-4" aria-hidden="true" />,
        loading: (
          <Loader2Icon className="size-4 animate-spin" aria-hidden="true" />
        ),
      }}
      style={
        {
          ...props.style,
          "--normal-bg": "var(--surface)",
          "--normal-text": "var(--ink)",
          "--normal-border": "var(--line-strong)",
          "--border-radius": "var(--radius)",
        } as React.CSSProperties
      }
      toastOptions={{
        ...toastOptions,
        closeButton: toastOptions.closeButton ?? true,
        closeButtonAriaLabel:
          toastOptions.closeButtonAriaLabel ?? "Dismiss notification",
        classNames: {
          ...classNames,
          toast: ["cn-toast", classNames.toast].filter(Boolean).join(" "),
        },
      }}
    />
  );
};

export { Toaster };
