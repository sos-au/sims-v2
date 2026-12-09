"use client";

import type { ReactNode } from "react";
import { AppRouterCacheProvider } from "@mui/material-nextjs/v16-appRouter";
import { createTheme, ThemeProvider } from "@mui/material/styles";

// Keep Rotation's warm surfaces, compact controls and indigo actions on every
// route, including portalled drawers/dialogs and unauthenticated pages.
const theme = createTheme({
  typography: {
    fontFamily: '"Source Sans 3", system-ui, sans-serif',
    button: { textTransform: "none", fontWeight: 600, letterSpacing: "normal" },
  },
  shape: { borderRadius: 8 },
  palette: {
    primary: { main: "#474d85", dark: "#373c6c", contrastText: "#fff" },
    background: { default: "#f7f4ee", paper: "#fffdfa" },
    text: { primary: "#252631", secondary: "#515360" },
    divider: "#dcd9d2",
  },
  components: {
    MuiButton: { defaultProps: { disableElevation: true, size: "small" } },
    MuiButtonBase: {
      defaultProps: { disableRipple: true },
      styleOverrides: {
        root: {
          "&.Mui-focusVisible": {
            outline: "2px solid var(--action)",
            outlineOffset: 2,
          },
        },
      },
    },
    MuiTextField: { defaultProps: { variant: "outlined", size: "small" } },
    MuiTable: { defaultProps: { size: "small" } },
    MuiPaper: { defaultProps: { elevation: 0 } },
    MuiChip: { defaultProps: { size: "small" } },
  },
});

export function MaterialProvider({ children }: { children: ReactNode }) {
  return (
    <AppRouterCacheProvider options={{ enableCssLayer: true }}>
      <ThemeProvider theme={theme}>{children}</ThemeProvider>
    </AppRouterCacheProvider>
  );
}
