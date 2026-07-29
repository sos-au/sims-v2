import {
  createRuntimeState,
  startRuntime,
  stopRuntime,
  waitForHttp,
  writeRuntimeState,
} from "./compose-runtime";

export default async function globalSetup(): Promise<void> {
  const state = createRuntimeState();
  writeRuntimeState(state);
  try {
    startRuntime(state);
    await waitForHttp(
      `${state.apiUrl}/health`,
      (response, body) => {
        const payload = JSON.parse(body) as { status?: unknown };
        return response.ok && payload.status === "ok";
      },
      Number(process.env.SIMS_E2E_RUNTIME_TIMEOUT_MS ?? 180_000),
    );
    await waitForHttp(
      `${state.frontendUrl}/sign-in`,
      (response, body) => response.ok && body.includes("SIMS"),
      Number(process.env.SIMS_E2E_RUNTIME_TIMEOUT_MS ?? 180_000),
    );
  } catch (error) {
    stopRuntime(state);
    throw error;
  }
}
