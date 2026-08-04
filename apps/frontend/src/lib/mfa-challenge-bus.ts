/**
 * Promise bridge for the MFA challenge dialog hosted in AppShell.
 * Privileged API helpers call `promptTotpCode()` when they get a step-up 403.
 */

type Pending = {
  resolve: (code: string) => void;
  reject: (reason?: unknown) => void;
};

type Listener = (open: boolean) => void;

let pending: Pending | null = null;
const listeners = new Set<Listener>();

function notify(open: boolean) {
  for (const listener of listeners) listener(open);
}

export function subscribeMfaChallenge(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function promptTotpCode(): Promise<string> {
  if (pending) {
    pending.reject(new Error("Another MFA challenge is already open"));
    pending = null;
  }
  return new Promise<string>((resolve, reject) => {
    pending = { resolve, reject };
    notify(true);
  });
}

export function submitTotpCode(code: string) {
  const current = pending;
  pending = null;
  notify(false);
  current?.resolve(code.trim());
}

export function cancelTotpPrompt() {
  const current = pending;
  pending = null;
  notify(false);
  current?.reject(new DOMException("MFA challenge cancelled", "AbortError"));
}
