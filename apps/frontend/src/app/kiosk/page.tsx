import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

const RELEASE_VERSION = process.env.NEXT_PUBLIC_APP_VERSION || "dev";

export default function KioskWelcomePage() {
  return (
    <Box component="main" className="kiosk-welcome field-sheet">
      <div className="kiosk-welcome-identity">
        <Typography component="h1" variant="h2" className="kiosk-welcome-name">
          SIMS
        </Typography>
        <Typography
          component="p"
          variant="body2"
          className="kiosk-welcome-version"
        >
          v{RELEASE_VERSION}
        </Typography>
      </div>
      <Typography component="p" className="kiosk-welcome-prompt">
        Please scan your card to continue
      </Typography>
    </Box>
  );
}
