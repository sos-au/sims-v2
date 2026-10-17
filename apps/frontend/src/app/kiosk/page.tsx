const RELEASE_VERSION = process.env.NEXT_PUBLIC_APP_VERSION || "dev";

export default function KioskWelcomePage() {
  return (
    <div
      style={{
        height: "100dvh",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        background: "var(--surface, #fff)",
        color: "var(--ink, #1a1a1a)",
        fontFamily: "system-ui, -apple-system, sans-serif",
        textAlign: "center",
        padding: "0 24px",
        userSelect: "none",
        WebkitUserSelect: "none",
      }}
    >
      <h1
        style={{
          fontSize: 48,
          fontWeight: 700,
          margin: 0,
          letterSpacing: "-0.02em",
        }}
      >
        SIMS
      </h1>
      <p
        style={{
          fontSize: 14,
          margin: "4px 0 0",
          color: "var(--ink-faint, #888)",
        }}
      >
        v{RELEASE_VERSION}
      </p>
      <p
        style={{
          fontSize: 20,
          margin: "40px 0 0",
          fontWeight: 400,
          color: "var(--ink-soft, #555)",
        }}
      >
        Please scan your card to continue
      </p>
    </div>
  );
}
