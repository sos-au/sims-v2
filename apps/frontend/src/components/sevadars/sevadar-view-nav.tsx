import Link from "next/link";

const views = [
  { href: "/sevadars", label: "Sevadars" },
  { href: "/sevadars/assignments", label: "Seva assignments" },
] as const;

export function SevadarViewNav({
  current,
}: {
  current: (typeof views)[number]["href"];
}) {
  return (
    <nav
      className="tabs"
      aria-label="Sevadars views"
      style={{ marginBottom: 16 }}
    >
      {views.map(({ href, label }) => (
        <Link
          key={href}
          href={href}
          className={current === href ? "tab on" : "tab"}
          aria-current={current === href ? "page" : undefined}
        >
          {label}
        </Link>
      ))}
    </nav>
  );
}
