import type { Metadata } from "next";
import { ReactQueryProvider } from "@/components/providers/react-query-provider";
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
  // Public Sans is loaded via the @import in globals.css; the base layer sets
  // the paper background + ink foreground, so no bg override here.
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full">
        <ReactQueryProvider>{children}</ReactQueryProvider>
        <Toaster />
      </body>
    </html>
  );
}
