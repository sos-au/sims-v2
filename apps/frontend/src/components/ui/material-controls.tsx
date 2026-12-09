"use client";

import type { ComponentPropsWithRef } from "react";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import Paper from "@mui/material/Paper";
import Table from "@mui/material/Table";
import Link from "next/link";

/** Keep the hub tiles real Next links, including keyboard and open-in-new-tab behaviour. */
export function NavigationTile(props: ComponentPropsWithRef<typeof Link>) {
  return <ButtonBase component={Link} {...props} />;
}

/** Preserve the native button contract while mapping SIMS action intent to Material. */
export function ActionButton({
  className,
  type = "submit",
  ...props
}: ComponentPropsWithRef<"button">) {
  const has = (name: string) => className?.split(/\s+/).includes(name);
  const destructive = has("btn-danger");
  return (
    <Button
      {...props}
      type={type}
      className={className}
      color={destructive ? "error" : "primary"}
      variant={
        has("btn-primary") || destructive
          ? "contained"
          : has("btn-soft")
            ? "text"
            : "outlined"
      }
      size={has("btn-sm") ? "small" : "medium"}
      // Keep a disabled native button as the pointer target (and retain its
      // explanatory title). The disabled attribute itself blocks activation.
      sx={{
        "&.Mui-disabled": { pointerEvents: "auto", cursor: "not-allowed" },
      }}
    />
  );
}

/** Semantic div is intentional: legacy cards can contain labelled sections and forms. */
export function Surface(props: ComponentPropsWithRef<"div">) {
  return <Paper variant="outlined" {...props} />;
}

export function SectionSurface(props: ComponentPropsWithRef<"section">) {
  return <Paper component="section" variant="outlined" {...props} />;
}

export function FormSurface(props: ComponentPropsWithRef<"form">) {
  return <Paper component="form" variant="outlined" {...props} />;
}

export function RecordsTable(props: ComponentPropsWithRef<"table">) {
  return <Table {...props} />;
}
