import type { Metadata } from "next";
import { ReactQueryProvider } from "@/components/providers/react-query-provider";
import { MaterialProvider } from "@/components/providers/material-provider";
import { Toaster } from "@/components/ui/sonner";
import "./globals.css";

export const metadata: Metadata = {
  title: "SIMS — Sevadar Information Management System",
  description: "Manage sevadar rotations, assignments, and waitlists",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  // THESIS: Make centre records clear at a glance, not a dashboard theatre.
  // OWN-WORLD: Graphite records, warm paper and indigo actions.
  // STORY: The visitor records one dated count, then checks previous figures.
  // FIRST VIEWPORT: Title rail, export tools, grouped entry form, history start.
  // FORM: Field Sheet, alternate direction 6, seed 14e5118e.
  // FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, and DESIGN.md
  return (
    <html lang="en" className="h-full antialiased">
      <body
        className="min-h-full"
        data-design-seed="14e5118e"
        data-design-world="field-sheet"
      >
        <MaterialProvider>
          <ReactQueryProvider>{children}</ReactQueryProvider>
          <Toaster />
        </MaterialProvider>
      </body>
    </html>
  );
}
