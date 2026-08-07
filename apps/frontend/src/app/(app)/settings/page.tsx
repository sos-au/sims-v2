"use client";

/**
 * Settings hub — links into the admin sub-pages. Each card is gated by the
 * permission its target page requires, so a user only sees what they can open.
 */
import Link from "next/link";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

interface SettingsCard {
  href: string;
  icon: string;
  title: string;
  desc: string;
  perm: string | null;
  centreScoped?: boolean;
}

const CARDS: SettingsCard[] = [
  {
    href: "/settings/security",
    icon: "settings",
    title: "Security",
    desc: "Authenticator enrolment for privileged step-up actions.",
    perm: null as string | null,
  },
  {
    href: "/settings/roles",
    icon: "people",
    title: "Roles & permissions",
    desc: "Assign and revoke roles per user, scoped to a centre.",
    perm: "role.assign",
  },
  {
    href: "/settings/activity-log",
    icon: "clock",
    title: "Activity log",
    desc: "Who changed what, and when — across sevadars, rotation and roles.",
    perm: "audit.read",
  },
  {
    href: "/settings/document-types",
    icon: "list",
    title: "Document types",
    desc: "What documents sevadars can upload, and which ones are required.",
    perm: "document_type.manage",
  },
  {
    href: "/settings/certificate-types",
    icon: "id",
    title: "Certificate types",
    desc: "What certificates & licenses sevadars can hold, and what each one requires.",
    perm: "certificate_type.manage",
  },
  {
    href: "/settings/seva-areas",
    icon: "columns",
    title: "Seva areas",
    desc: "The shared category, area and sub-area taxonomy used by every centre.",
    perm: "seva_area.manage",
  },
  {
    href: "/settings/events",
    icon: "calendar",
    title: "Events",
    desc: "Create and schedule the events used by attendance and seva planning.",
    perm: "event.read",
    centreScoped: true,
  },
  {
    href: "/settings/check-in",
    icon: "id",
    title: "Check-in policy",
    desc: "Set certificate and Tour gates for attendance check-in.",
    perm: "check_in_policy.manage",
    centreScoped: true,
  },
];

export default function SettingsPage() {
  const { can, canInCentre, isLoading } = useCurrentUser();
  const { centreId } = useCentre();

  if (isLoading) return null;

  const visible = CARDS.filter(
    (card) =>
      card.perm === null ||
      (card.centreScoped ? canInCentre(card.perm, centreId) : can(card.perm)),
  );

  return (
    <div className="page fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">Admin</div>
          <h1 className="title">Settings</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            Roles, activity and system configuration
          </p>
        </div>
      </div>

      {visible.length === 0 && (
        <div className="card card-pad faint" style={{ textAlign: "center" }}>
          Nothing to configure here yet — none of the settings sections apply to
          your role.
        </div>
      )}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))",
          gap: 14,
        }}
      >
        {visible.map((c) => (
          <Link
            key={c.href}
            href={c.href}
            className="card card-pad"
            style={{
              display: "block",
              textDecoration: "none",
              color: "inherit",
            }}
          >
            <div
              style={{
                width: 40,
                height: 40,
                borderRadius: 10,
                background: "var(--indigo-tint2)",
                color: "var(--indigo)",
                display: "grid",
                placeItems: "center",
                marginBottom: 12,
              }}
            >
              <Icon name={c.icon} style={{ width: 20, height: 20 }} />
            </div>
            <div style={{ fontWeight: 700, fontSize: 14.5 }}>{c.title}</div>
            <p className="faint" style={{ fontSize: 12.5, marginTop: 4 }}>
              {c.desc}
            </p>
          </Link>
        ))}
      </div>
    </div>
  );
}
