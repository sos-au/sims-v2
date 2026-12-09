"use client";

import Button from "@mui/material/Button";
import Divider from "@mui/material/Divider";
import ListItemIcon from "@mui/material/ListItemIcon";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import { Check, Columns3 } from "lucide-react";
import { useId, useState } from "react";
import styles from "./resizable-roster-table.module.css";

export function RosterColumns({
  options,
  hidden,
  resized,
  onToggle,
  onResetWidths,
  onResetAll,
}: {
  options: { id: string; label: string }[];
  hidden: string[];
  resized: boolean;
  onToggle: (id: string) => void;
  onResetWidths: () => void;
  onResetAll: () => void;
}) {
  const [anchor, setAnchor] = useState<HTMLButtonElement | null>(null);
  const menuId = useId();
  return (
    <div className={styles.tools}>
      <Button
        type="button"
        variant="outlined"
        size="small"
        startIcon={<Columns3 size={16} aria-hidden />}
        aria-haspopup="menu"
        aria-expanded={Boolean(anchor)}
        aria-controls={anchor ? menuId : undefined}
        onClick={(event) => setAnchor(event.currentTarget)}
      >
        Columns
      </Button>
      <Menu
        anchorEl={anchor}
        open={Boolean(anchor)}
        onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{
          paper: { style: { maxWidth: "95vw", maxHeight: "80dvh" } },
          list: { id: menuId, "aria-label": "Roster columns", dense: true },
        }}
      >
        {options.map(({ id, label }) => {
          const checked = !hidden.includes(id);
          return (
            <MenuItem
              key={id}
              role="menuitemcheckbox"
              aria-checked={checked}
              onClick={() => onToggle(id)}
            >
              <ListItemIcon>
                {checked && <Check size={16} aria-hidden />}
              </ListItemIcon>
              {label}
            </MenuItem>
          );
        })}
        <Divider />
        <MenuItem
          disabled={!resized}
          onClick={() => {
            onResetWidths();
            setAnchor(null);
          }}
        >
          Reset column widths
        </MenuItem>
        <MenuItem
          disabled={!resized && hidden.length === 0}
          onClick={() => {
            onResetAll();
            setAnchor(null);
          }}
        >
          Restore defaults
        </MenuItem>
      </Menu>
    </div>
  );
}
