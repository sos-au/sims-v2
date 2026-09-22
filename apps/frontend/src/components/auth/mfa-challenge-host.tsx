"use client";

import * as React from "react";
import { feedback } from "@/lib/feedback";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  cancelTotpPrompt,
  submitTotpCode,
  subscribeMfaChallenge,
} from "@/lib/mfa-challenge-bus";

/** Hosted once in AppShell; opens when privileged APIs need TOTP step-up. */
export function MfaChallengeHost() {
  const [open, setOpen] = React.useState(false);
  const [code, setCode] = React.useState("");
  const inputRef = React.useRef<HTMLInputElement>(null);

  React.useEffect(() => {
    return subscribeMfaChallenge((next) => {
      setOpen(next);
      if (next) {
        setCode("");
        queueMicrotask(() => inputRef.current?.focus());
      }
    });
  }, []);

  function onOpenChange(next: boolean) {
    if (!next && open) cancelTotpPrompt();
    setOpen(next);
  }

  function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    const trimmed = code.trim();
    if (trimmed.length < 6) {
      feedback.error("Enter the 6-digit authenticator code");
      return;
    }
    submitTotpCode(trimmed);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md" showCloseButton>
        <DialogHeader>
          <DialogTitle>Confirm with authenticator</DialogTitle>
          <DialogDescription>
            This action needs a fresh TOTP step-up. Enter the code from your
            authenticator app.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} className="space-y-4">
          <Input
            ref={inputRef}
            inputMode="text"
            autoComplete="one-time-code"
            placeholder="TOTP or recovery code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            maxLength={24}
          />
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </Button>
            <Button type="submit">Continue</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
