"use client";

/**
 * Sidebar — grouped nav, active item driven by pathname, collapsible, user chip
 * footer. Nav items are filtered by the current user's permissions (an item with
 * no `perm` is always shown); empty sections are dropped. The footer shows the
 * real signed-in user and their highest role.
 */
import * as React from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Icon } from "@/components/icon";
import { Avatar } from "@/components/primitives";
import { useWaitlistCount } from "@/lib/people-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { logout } from "@/lib/api";

const RELEASE_VERSION = process.env.NEXT_PUBLIC_APP_VERSION || "dev";
const BUILD_ID = process.env.NEXT_PUBLIC_BUILD_ID || "local";

interface NavItem {
  href: string;
  label: string;
  icon: string;
  badge?: "live" | number;
  /** Permission required to see this item; omitted → always visible. */
  perm?: string | string[];
}

interface NavSection {
  section: string;
  items: NavItem[];
}

export function Sidebar({
  collapsed,
  onNavigate,
  onToggle,
}: {
  collapsed: boolean;
  onNavigate?: () => void;
  onToggle: () => void;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const [isLoggingOut, setIsLoggingOut] = React.useState(false);
  const waitlistCount = useWaitlistCount();
  const { can, fullName, highestRoleLabel } = useCurrentUser();

  async function handleLogout() {
    if (isLoggingOut) return;
    setIsLoggingOut(true);
    await logout();
    router.push("/sign-in");
    router.refresh();
  }

  const NAV: NavSection[] = [
    {
      section: "Overview",
      items: [{ href: "/", label: "Dashboard", icon: "dashboard" }],
    },
    {
      section: "People",
      items: [
        {
          href: "/sevadars",
          label: "Sevadars",
          icon: "people",
          perm: "sevadar.read",
        },
        {
          href: "/sangat",
          label: "Sangat",
          icon: "sangat",
          perm: "sangat.read",
        },
        {
          href: "/sangat-attendance",
          label: "Sangat Attendance",
          icon: "attendance",
          perm: "sangat_attendance.read",
        },
        {
          href: "/waitlist",
          label: "Waitlist",
          icon: "waitlist",
          badge: waitlistCount,
          perm: "waitlist.read",
        },
        {
          href: "/visitors",
          label: "Visitors",
          icon: "visitors",
          perm: "sevadar.read",
        },
      ],
    },
    {
      section: "Seva",
      items: [
        {
          href: "/attendance",
          label: "Attendance",
          icon: "attendance",
          perm: "sevadar.read",
        },
        {
          href: "/allocation",
          label: "Allocation",
          icon: "demand",
          perm: "seva_demand.read",
        },
      ],
    },
    {
      section: "Rotation",
      items: [
        {
          href: "/rotation",
          label: "Rotation planner",
          icon: "rotation",
          badge: "live",
          perm: "rotation.read",
        },
      ],
    },
    {
      section: "Admin",
      items: [
        {
          href: "/id-cards",
          label: "ID cards",
          icon: "id",
          perm: "id_cards.read",
        },
        {
          href: "/reports",
          label: "Reports",
          icon: "reports",
          perm: [
            "reports.allocation.read",
            "reports.compliance.read",
            "reports.induction.read",
            "reports.certificate.read",
          ],
        },
        { href: "/settings", label: "Settings", icon: "settings" },
      ],
    },
  ];

  // Drop items the user lacks permission for, then drop now-empty sections.
  const visibleNav = NAV.map((grp) => ({
    ...grp,
    items: grp.items.filter((it) => !it.perm || can(it.perm)),
  })).filter((grp) => grp.items.length > 0);

  const isActive = (href: string) => {
    if (href === "/") return pathname === "/";
    // Hub path: exact only so /reports/allocation activates report nav, not Reports hub.
    if (href === "/reports") return pathname === "/reports";
    if (href === "/id-cards")
      return pathname === "/id-cards" || pathname.startsWith("/id-cards/");
    return pathname === href || pathname.startsWith(href + "/");
  };

  return (
    <aside className="sidebar">
      <div className="sidebar-brand">
        <div className="brand-mark">S</div>
        <div style={{ minWidth: 0 }}>
          <div className="brand-name">SIMS</div>
          <div className="brand-sub">Sevadar Info Mgmt</div>
        </div>
      </div>
      <button
        className="collapse-btn"
        onClick={onToggle}
        aria-label="Toggle sidebar"
      >
        <Icon name="chevLeft" />
      </button>
      <nav
        style={{
          flex: 1,
          overflowY: "auto",
          overflowX: "hidden",
          paddingBottom: 8,
        }}
      >
        {visibleNav.map((grp) => (
          <div className="nav-section" key={grp.section}>
            <div className="nav-label">{grp.section}</div>
            {grp.items.map((it, i) => {
              const active = isActive(it.href);
              return (
                <Link
                  key={it.href + i}
                  href={it.href}
                  className={"nav-item" + (active ? " active" : "")}
                  onClick={onNavigate}
                  title={it.label}
                >
                  <Icon name={it.icon} />
                  <span className="nav-text">{it.label}</span>
                  {it.badge === "live" && !collapsed && (
                    <span
                      title="Rotation in progress"
                      style={{
                        marginLeft: "auto",
                        width: 8,
                        height: 8,
                        borderRadius: "50%",
                        background: "oklch(0.62 0.13 158)",
                        boxShadow: "0 0 0 3px oklch(0.62 0.13 158 / 0.25)",
                      }}
                    />
                  )}
                  {typeof it.badge === "number" &&
                    it.badge > 0 &&
                    !collapsed && <span className="nav-badge">{it.badge}</span>}
                </Link>
              );
            })}
          </div>
        ))}
      </nav>
      <div className="sidebar-foot">
        <button
          className="nav-item"
          disabled={isLoggingOut}
          onClick={handleLogout}
          aria-label={isLoggingOut ? "Signing out" : "Sign out"}
          title="Sign out"
        >
          <Avatar name={fullName || "User"} size={28} tone="gold" />
          <span
            className="nav-text"
            style={{
              display: "flex",
              flexDirection: "column",
              lineHeight: 1.2,
            }}
          >
            <span style={{ fontWeight: 700, fontSize: 13, color: "white" }}>
              {fullName || "User"}
            </span>
            <span style={{ fontSize: 11, color: "oklch(0.7 0.03 262)" }}>
              {highestRoleLabel ?? "No role"}
            </span>
            <span style={{ fontSize: 11, color: "white" }}>
              {isLoggingOut ? "Signing out..." : "Sign out"}
            </span>
          </span>
        </button>
        <div
          title={`Build ${BUILD_ID}`}
          style={{
            padding: "0 12px 10px",
            color: "oklch(0.62 0.02 262)",
            fontSize: 10,
            letterSpacing: "0.04em",
          }}
        >
          v{RELEASE_VERSION} - {BUILD_ID}
        </div>
      </div>
    </aside>
  );
}
