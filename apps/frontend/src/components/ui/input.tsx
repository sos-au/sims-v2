import * as React from "react";
import InputBase from "@mui/material/InputBase";

function Input({
  className,
  type,
  ref,
  disabled,
  required,
  readOnly,
  value,
  defaultValue,
  ...props
}: React.ComponentProps<"input">) {
  return (
    <InputBase
      size="small"
      fullWidth
      type={type}
      disabled={disabled}
      required={required}
      readOnly={readOnly}
      value={value}
      defaultValue={defaultValue}
      inputRef={ref}
      error={props["aria-invalid"] === true || props["aria-invalid"] === "true"}
      inputProps={{ "data-slot": "input", ...props, className }}
      // Implicit labels wrap this input in several settings forms. A notched
      // fieldset would add its legend text to those native accessible names.
      sx={{
        border: 1,
        borderColor: "divider",
        borderRadius: 1,
        "&.Mui-focused": { outline: "2px solid", outlineColor: "primary.main" },
        "&.Mui-error": { borderColor: "error.main" },
        "& input": { boxSizing: "border-box", minHeight: 36, px: 1.25 },
      }}
    />
  );
}

export { Input };
