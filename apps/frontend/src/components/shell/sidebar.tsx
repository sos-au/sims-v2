"use client";

/**
 * Sidebar — grouped nav, active item driven by pathname, collapsible, user chip
 * footer. Nav items are filtered by the current user's configured permissions
 * and roles; empty sections are dropped. The footer shows the real signed-in
 * user and their highest role.
 */
import * as React from "react";
import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import IconButton from "@mui/material/IconButton";
import List from "@mui/material/List";
import ListItemButton from "@mui/material/ListItemButton";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Icon } from "@/components/icon";
import { Avatar } from "@/components/primitives";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useImportCan } from "@/lib/hooks/use-import-can";
import { logout } from "@/lib/api";
import { mayAllocateTour } from "@/lib/tour-allocation";
import { useReviewCount, useReviewQueueOn } from "@/lib/attendance-review-api";

const RELEASE_VERSION = process.env.NEXT_PUBLIC_APP_VERSION || "dev";
const BUILD_ID = process.env.NEXT_PUBLIC_BUILD_ID || "local";

interface NavItem {
  href: string;
  label: string;
  icon: string;
  badge?: "live" | number;
  /** Permission required to see this item; omitted → always visible. */
  perm?: string | string[];
  /** Permission required on the database centre, for features that work on that centre only. */
  homeCentrePerm?: string | string[];
  /** Role required in addition to the permission; omitted → any role. */
  role?: string | string[];
  /** Hidden by runtime state, whatever the permissions say. */
  hidden?: boolean;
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
  const {
    user,
    can,
    hasRole,
    fullName,
    highestRoleLabel,
    isQrOnly,
    isTourOnly,
  } = useCurrentUser();
  const canImport = useImportCan();
  const isApprover = !isQrOnly && can("attendance.approve");
  const waiting = useReviewCount(isApprover).data ?? 0;
  const isManualOnly = !isQrOnly && !isApprover && can("attendance.manual");
  const queueOn = useReviewQueueOn(isManualOnly).data === true;

  async function handleLogout() {
    if (isLoggingOut) return;
    setIsLoggingOut(true);
    await logout();
    router.push("/sign-in");
    router.refresh();
  }

  const QR_NAV: NavSection[] = [
    {
      section: "Attendance",
      items: [{ href: "/check-in", label: "QR check-in", icon: "qr" }],
    },
  ];

  const NAV: NavSection[] = [
    {
      section: "People",
      items: [
        {
          href: "/sangat",
          label: "Sangat and Households",
          icon: "sangat",
          perm: "sangat.read",
        },
        {
          href: "/waitlist",
          label: "Waitlist",
          icon: "waitlist",
          perm: "waitlist.read",
        },
        {
          href: "/phone-tree",
          label: "Phone Tree",
          icon: "phone",
          perm: "phone_tree.read",
        },
        {
          href: "/sevadars",
          label: "Sevadars",
          icon: "people",
          perm: "sevadar.read",
        },
        {
          href: "/visitors",
          label: "Interstate Sevadars",
          icon: "globe",
          perm: "sevadar.read",
        },
      ],
    },
    {
      section: "Attendance",
      items: [
        {
          href: "/sangat-attendance",
          label: "Sangat Attendance",
          icon: "attendance",
          perm: "sangat_attendance.read",
        },
        {
          href: "/attendance",
          label: "Sevadar Attendance",
          icon: "attendance",
          perm: "sevadar.read",
        },
        {
          href: "/attendance/approvals",
          label: "Attendance Approvals",
          icon: "attendance",
          perm: ["attendance.approve", "attendance.manual"],
          hidden: !isApprover && !queueOn,
          badge: isApprover ? waiting : undefined,
        },
        {
          href: "/attendance-intake",
          label: "Attendance Import",
          icon: "attendance",
          homeCentrePerm: "attendance_import.read",
        },
        {
          href: "/temporary-cards",
          label: "Temporary cards",
          icon: "id",
          homeCentrePerm: ["temporary_profile.read", "temporary_profile.write"],
        },
        {
          href: "/todays_count",
          label: "Today's count",
          icon: "dashboard",
          homeCentrePerm: "todays_count.breakdown",
        },
      ],
    },
    {
      section: "Seva",
      items: [
        {
          href: "/seva",
          label: "Seva",
          icon: "demand",
          perm: "sevadar.read",
        },
        {
          href: "/allocation",
          label: "Allocation",
          icon: "demand",
          perm: "seva_demand.read",
        },
        {
          href: "/tour-eoi",
          label: "Tour EOIs",
          icon: "tour",
          perm: "tour_eoi.read",
        },
        {
          href: "/tour-eoi/allocation",
          label: "Tour seva allocation",
          icon: "tour",
          hidden: !mayAllocateTour(user),
        },
        {
          href: "/tour-prashad",
          label: "Sevadar Prashad",
          icon: "qr",
          hidden: !mayAllocateTour(user),
        },
      ],
    },
    {
      section: "Rotation",
      items: [
        {
          href: "/rotation",
          label: "Rotation Planner",
          icon: "rotation",
          perm: "rotation.read",
        },
      ],
    },
    {
      section: "Admin",
      items: [
        {
          href: "/id-cards",
          label: "ID Cards",
          icon: "id",
          perm: "id_cards.read",
        },
        {
          href: "/reports",
          label: "Reports",
          icon: "reports",
          perm: [
            "reports.dashboard.read",
            "reports.custom_report.read",
            "reports.allocation.read",
            "reports.compliance.read",
            "reports.induction.read",
            "reports.certificate.read",
          ],
        },
        {
          href: "/settings",
          label: "Settings",
          icon: "settings",
          hidden: isTourOnly,
        },
      ],
    },
  ];

  // Drop items unless every configured authorization dimension passes, then
  // drop now-empty sections. The backend independently enforces the same rule.
  const visibleNav = (isQrOnly ? QR_NAV : NAV)
    .map((grp) => ({
      ...grp,
      items: grp.items.filter(
        (it) =>
          !it.hidden &&
          (!it.perm || can(it.perm)) &&
          (!it.homeCentrePerm || canImport(it.homeCentrePerm)) &&
          (!it.role || hasRole(it.role)),
      ),
    }))
    .filter((grp) => grp.items.length > 0);

  const matches = (href: string) => {
    if (href === "/") return pathname === "/";
    // Reports stays active on every /reports/** route (Custom Reports redesign).
    if (href === "/reports")
      return pathname === "/reports" || pathname.startsWith("/reports/");
    if (href === "/id-cards") return pathname === href;
    return pathname === href || pathname.startsWith(href + "/");
  };
  // The longest matching href wins, so /attendance/approvals does not also
  // light up /attendance.
  const activeHref = visibleNav
    .flatMap((grp) => grp.items.map((it) => it.href))
    .filter(matches)
    .sort((a, b) => b.length - a.length)[0];
  const isActive = (href: string) => href === activeHref;

  return (
    <Box component="aside" id="sims-primary-sidebar" className="sidebar">
      <div className="sidebar-brand">
        <div className="sidebar-brand-copy">
          <div className="brand-name">SIMS</div>
          <div className="brand-subline">
            <div className="brand-sub">Sevadar Info Mgmt</div>
            <span className="brand-version" title={`Build ${BUILD_ID}`}>
              v{RELEASE_VERSION}
              <span className="brand-build"> · {BUILD_ID}</span>
            </span>
          </div>
        </div>
      </div>
      <IconButton
        className="collapse-btn"
        onClick={onToggle}
        aria-label="Toggle sidebar"
        aria-expanded={!collapsed}
      >
        <Icon name="chevLeft" />
      </IconButton>
      <List
        component="nav"
        aria-label="Main navigation"
        disablePadding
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
                <ListItemButton
                  component={Link}
                  key={it.href + i}
                  href={it.href}
                  className={"nav-item" + (active ? " active" : "")}
                  selected={active}
                  aria-current={active ? "page" : undefined}
                  onClick={onNavigate}
                  title={it.label}
                  aria-label={
                    typeof it.badge === "number" && it.badge > 0
                      ? `${it.label}, ${it.badge} waiting`
                      : undefined
                  }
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
                  {typeof it.badge === "number" && it.badge > 0 && (
                    <span className="nav-badge" aria-hidden="true">
                      {it.badge}
                    </span>
                  )}
                </ListItemButton>
              );
            })}
          </div>
        ))}
      </List>
      <div className="sidebar-foot">
        <div className="sidebar-user-identity">
          <Avatar name={fullName || "User"} size={38} tone="brand" />
          <span className="sidebar-user-details nav-text">
            <span className="sidebar-user-name">{fullName || "User"}</span>
            <span className="sidebar-user-role">
              {highestRoleLabel ?? "No role"}
            </span>
          </span>
        </div>
        <ButtonBase
          className="sidebar-signout"
          disabled={isLoggingOut}
          onClick={handleLogout}
          aria-label={isLoggingOut ? "Signing out" : "Sign out"}
          title="Sign out"
        >
          <Icon name="logout" />
          <span className="nav-text">
            {isLoggingOut ? "Signing out..." : "Sign out"}
          </span>
        </ButtonBase>
      </div>
    </Box>
  );
}
