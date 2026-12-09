import TextField, { type TextFieldProps } from "@mui/material/TextField";

/** Use the device's native select menu inside an outlined Material field. */
export function FilterSelect({
  title,
  ...props
}: Pick<
  TextFieldProps,
  "label" | "value" | "name" | "disabled" | "onChange" | "children" | "title"
>) {
  return (
    <TextField
      {...props}
      select
      size="small"
      fullWidth
      slotProps={{
        select: { native: true },
        inputLabel: { shrink: true, style: { maxWidth: "120%" } },
        htmlInput: { title, style: { paddingRight: "2rem" } },
      }}
    />
  );
}
