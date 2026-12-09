"use client";

/**
 * Settings hub — links into the admin sub-pages. Each card is gated by the
 * permission its target page requires, so a user only sees what they can open.
 */
import { NavigationTile } from "@/components/ui/material-controls";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { mayManageTourEoiFeed } from "@/lib/tour-eoi";

interface SettingsCard {
  href: string;
  icon: string;
  title: string;
  desc: string;
  perm: string | string[] | null;
  centreScoped?: boolean;
  /** Needs a national role holding this permission. */
  nationalPerm?: string;
  nationalAdminOnly?: boolean;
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
    href: "/settings/centres",
    icon: "columns",
    title: "Centres",
    desc: "Manage centre details and parent or satellite catalogue ownership.",
    perm: ["centre.read", "centre.write"],
  },
  {
    href: "/settings/users",
    icon: "people",
    title: "User Management",
    desc: "Create local accounts and reset passwords. Centre access is managed separately.",
    perm: ["user.read", "user.write", "user.delete"],
  },
  {
    href: "/settings/roles",
    icon: "people",
    title: "Roles & Permissions",
    desc: "Assign and revoke roles per user, scoped to a centre.",
    perm: ["role.read", "role.assign", "role.manage"],
  },
  {
    href: "/settings/attendance-approvals",
    icon: "attendance",
    title: "Attendance approvals",
    desc: "Set how old, or how many, manual attendance records need an approver.",
    perm: null,
    nationalPerm: "role.manage",
  },
  {
    href: "/settings/tour-eoi",
    icon: "refresh",
    title: "Tour EOI feed",
    desc: "Connect the external feed, map tour locations to SIMS centres and schedule syncs.",
    perm: null,
    nationalAdminOnly: true,
  },
  {
    href: "/settings/activity-log",
    icon: "clock",
    title: "Activity Log",
    desc: "Who changed what, and when — across sevadars, rotation and roles.",
    perm: "audit.read",
  },
  {
    href: "/settings/document-types",
    icon: "list",
    title: "Document Types",
    desc: "What documents sevadars can upload, and which ones are required.",
    perm: "document_type.manage",
  },
  {
    href: "/settings/suburbs",
    icon: "mapPin",
    title: "Suburbs",
    desc: "Maintain the canonical suburb and postcode list used by member addresses.",
    perm: "suburb.manage",
  },
  {
    href: "/settings/certificate-types",
    icon: "id",
    title: "Certificate Types",
    desc: "What certificates & licenses sevadars can hold, and what each one requires.",
    perm: "certificate_type.manage",
  },
  {
    href: "/settings/seva-areas",
    icon: "columns",
    title: "Seva Areas",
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
    title: "Check-in Policy",
    desc: "Set certificate, Tour and active seva rules for check-in.",
    perm: "check_in_policy.manage",
    centreScoped: true,
  },
];

export default function SettingsPage() {
  const { can, canInCentre, isLoading, isNational, user } = useCurrentUser();
  const { centreId } = useCentre();

  if (isLoading) return null;

  const visible = CARDS.filter((card) => {
    if (card.nationalAdminOnly) return mayManageTourEoiFeed(user);
    if (card.nationalPerm) {
      return (
        isNational &&
        (user?.national_permissions ?? []).includes(card.nationalPerm)
      );
    }
    return (
      card.perm === null ||
      (card.centreScoped ? canInCentre(card.perm, centreId) : can(card.perm))
    );
  });

  return (
    <div className="page fade-in field-sheet field-sheet-list settings-hub-page">
      <div className="page-head">
        <div>
          <h1 className="title">Settings</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            Roles, activity and system configuration
          </p>
        </div>
      </div>

      {visible.length === 0 && (
        <div className="section-empty faint">
          Nothing to configure here yet — none of the settings sections apply to
          your role.
        </div>
      )}

      {visible.length > 0 && (
        <nav className="section-register" aria-label="Settings sections">
          {visible.map((c) => (
            <NavigationTile
              key={c.href}
              href={c.href}
              className="section-register-row"
            >
              <span className="section-register-icon" aria-hidden="true">
                <Icon name={c.icon} style={{ width: 20, height: 20 }} />
              </span>
              <span className="section-register-copy">
                <strong>{c.title}</strong>
                <span>{c.desc}</span>
              </span>
              <Icon name="chevRight" className="section-register-arrow" />
            </NavigationTile>
          ))}
        </nav>
      )}
    </div>
  );
}
