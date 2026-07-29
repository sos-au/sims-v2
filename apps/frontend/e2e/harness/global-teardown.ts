import {
  readRuntimeState,
  removeRuntimeState,
  stopRuntime,
} from "./compose-runtime";

export default async function globalTeardown(): Promise<void> {
  const state = readRuntimeState();
  if (!state) return;
  stopRuntime(state);
  removeRuntimeState();
}
