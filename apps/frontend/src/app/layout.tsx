import type { Metadata } from "next";
import { ClerkProvider } from "@clerk/nextjs";
import { ReactQueryProvider } from "@/components/providers/react-query-provider";
import { Toaster } from "@/components/ui/sonner";
import { DEV_NO_AUTH } from "@/lib/auth-config";
import { ClerkTokenBridge } from "@/components/clerk-token-bridge";
import "./globals.css";

export const metadata: Metadata = {
  title: "SIMS — Seva Information Management System",
  description: "Manage sevadar rotations, assignments, and waitlists",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  // Public Sans is loaded via the @import in globals.css; the base layer sets
  // the paper background + ink foreground, so no bg override here.
  const tree = (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full">
        <ReactQueryProvider>{children}</ReactQueryProvider>
        <Toaster />
      </body>
    </html>
  );

  // In local dev-no-auth mode we skip ClerkProvider entirely (no key required).
  return DEV_NO_AUTH ? (
    tree
  ) : (
    <ClerkProvider>
      <ClerkTokenBridge />
      {tree}
    </ClerkProvider>
  );
}
