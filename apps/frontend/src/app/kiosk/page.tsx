const RELEASE_VERSION = process.env.NEXT_PUBLIC_APP_VERSION || "dev";

export default function KioskWelcomePage() {
  return (
    <main className="kiosk-welcome field-sheet">
      <div className="kiosk-welcome-identity">
        <h1 className="kiosk-welcome-name">SIMS</h1>
        <p className="kiosk-welcome-version">v{RELEASE_VERSION}</p>
      </div>
      <p className="kiosk-welcome-prompt">Please scan your card to continue</p>
    </main>
  );
}
