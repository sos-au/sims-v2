import { spawnSync } from "node:child_process";
import {
  appendFileSync,
  existsSync,
  mkdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import path from "node:path";

export interface RuntimeState {
  projectName: string;
  repoRoot: string;
  composeFile: string;
  artifactDir: string;
  logPath: string;
  frontendUrl: string;
  apiUrl: string;
  backendPort: string;
  frontendPort: string;
  sqliteDbName: string;
  startedAt: string;
}

interface CommandResult {
  stdout: string;
  stderr: string;
}

interface CommandOptions {
  allowFailure?: boolean;
  env?: Record<string, string>;
  label: string;
  timeoutMs: number;
}

const frontendRoot = path.resolve(process.cwd());
const repoRoot = path.resolve(frontendRoot, "../..");
const artifactDir = path.resolve(
  frontendRoot,
  process.env.PLAYWRIGHT_ARTIFACT_DIR ?? ".cache/playwright",
);
const composeFile = path.join(repoRoot, "docker-compose.yml");

export const runtimeStatePath = path.join(artifactDir, "runtime-state.json");

function appendLog(logPath: string, label: string, output: string): void {
  if (!output) return;
  appendFileSync(logPath, `\n## ${label}\n${output}`);
}

function runCommand(
  command: string,
  args: string[],
  state: RuntimeState,
  options: CommandOptions,
): CommandResult {
  const result = spawnSync(command, args, {
    cwd: state.repoRoot,
    env: { ...process.env, ...options.env },
    encoding: "utf8",
    maxBuffer: 20 * 1024 * 1024,
    timeout: options.timeoutMs,
  });
  const stdout = result.stdout?.toString() ?? "";
  const stderr = result.stderr?.toString() ?? "";
  appendLog(state.logPath, options.label, `${stdout}${stderr}`);

  if (result.error && !options.allowFailure) {
    throw result.error;
  }
  if (result.status !== 0 && !options.allowFailure) {
    throw new Error(
      `${options.label} failed with exit ${result.status ?? "signal"}: ${stderr || stdout}`,
    );
  }
  return { stdout, stderr };
}

function composeArgs(state: RuntimeState, args: string[]): string[] {
  return ["compose", "-p", state.projectName, "-f", state.composeFile, ...args];
}

function composeEnv(state: RuntimeState): Record<string, string> {
  return {
    SIMS_E2E_BACKEND_PORT: state.backendPort,
    SIMS_E2E_FRONTEND_MODE: "production",
    SIMS_E2E_FRONTEND_PORT: state.frontendPort,
    SIMS_E2E_SQLITE_DB_NAME: state.sqliteDbName,
  };
}

function normaliseProjectName(value: string): string {
  const normalised = value.toLowerCase().replace(/[^a-z0-9_-]/g, "");
  if (!normalised || !/^[a-z0-9]/.test(normalised)) {
    throw new Error(
      "SIMS_E2E_COMPOSE_PROJECT must start with a letter or digit",
    );
  }
  return normalised.slice(0, 63);
}

export function createRuntimeState(): RuntimeState {
  const backendPort = process.env.SIMS_E2E_BACKEND_PORT ?? "18080";
  const frontendPort = process.env.SIMS_E2E_FRONTEND_PORT ?? "13100";
  const projectName = normaliseProjectName(
    process.env.SIMS_E2E_COMPOSE_PROJECT ??
      `simsv2e2e${process.pid}${Date.now().toString(36)}`,
  );
  return {
    projectName,
    repoRoot,
    composeFile,
    artifactDir,
    logPath: path.join(artifactDir, "compose.log"),
    frontendUrl:
      process.env.SIMS_E2E_FRONTEND_URL ?? `http://localhost:${frontendPort}`,
    apiUrl: process.env.SIMS_E2E_API_URL ?? `http://localhost:${backendPort}`,
    backendPort,
    frontendPort,
    sqliteDbName: process.env.SIMS_E2E_SQLITE_DB_NAME ?? "sims-e2e.db",
    startedAt: new Date().toISOString(),
  };
}

export function writeRuntimeState(state: RuntimeState): void {
  mkdirSync(state.artifactDir, { recursive: true });
  writeFileSync(runtimeStatePath, `${JSON.stringify(state, null, 2)}\n`);
  writeFileSync(
    state.logPath,
    `SIMS browser harness runtime\nproject=${state.projectName}\n`,
  );
}

export function readRuntimeState(): RuntimeState | null {
  if (!existsSync(runtimeStatePath)) return null;
  return JSON.parse(readFileSync(runtimeStatePath, "utf8")) as RuntimeState;
}

export async function waitForHttp(
  url: string,
  accepts: (response: Response, body: string) => boolean,
  timeoutMs: number,
): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  let lastError = "no response";

  while (Date.now() < deadline) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 3_000);
    try {
      const response = await fetch(url, { signal: controller.signal });
      const body = await response.text();
      if (accepts(response, body)) return;
      lastError = `${response.status} ${body.slice(0, 200)}`;
    } catch (error) {
      lastError = error instanceof Error ? error.message : String(error);
    } finally {
      clearTimeout(timeout);
    }
    await new Promise((resolve) => setTimeout(resolve, 1_000));
  }

  throw new Error(`Timed out waiting for ${url}: ${lastError}`);
}

export function startRuntime(state: RuntimeState): void {
  runCommand(
    "docker",
    composeArgs(state, ["down", "--volumes", "--remove-orphans"]),
    state,
    {
      allowFailure: true,
      env: composeEnv(state),
      label: "docker compose down before start",
      timeoutMs: 60_000,
    },
  );
  runCommand(
    "docker",
    composeArgs(state, ["up", "--build", "--detach"]),
    state,
    {
      env: composeEnv(state),
      label: "docker compose up",
      timeoutMs: Number(process.env.SIMS_E2E_COMPOSE_UP_TIMEOUT_MS ?? 600_000),
    },
  );
}

export function stopRuntime(state: RuntimeState): void {
  runCommand("docker", composeArgs(state, ["logs", "--no-color"]), state, {
    allowFailure: true,
    env: composeEnv(state),
    label: "docker compose logs",
    timeoutMs: 120_000,
  });
  runCommand(
    "docker",
    composeArgs(state, [
      "down",
      "--volumes",
      "--remove-orphans",
      "--timeout",
      "10",
    ]),
    state,
    {
      env: composeEnv(state),
      label: "docker compose down after run",
      timeoutMs: 120_000,
    },
  );

  const containerProbe = runCommand(
    "docker",
    [
      "ps",
      "--all",
      "--filter",
      `label=com.docker.compose.project=${state.projectName}`,
      "--format",
      "{{.ID}}",
    ],
    state,
    { label: "docker container cleanup probe", timeoutMs: 30_000 },
  );
  const volumeProbe = runCommand(
    "docker",
    [
      "volume",
      "ls",
      "--filter",
      `label=com.docker.compose.project=${state.projectName}`,
      "--format",
      "{{.Name}}",
    ],
    state,
    { label: "docker volume cleanup probe", timeoutMs: 30_000 },
  );
  const leftovers = [
    containerProbe.stdout.trim(),
    volumeProbe.stdout.trim(),
  ].filter(Boolean);
  if (leftovers.length > 0) {
    throw new Error(`Compose cleanup left resources: ${leftovers.join(", ")}`);
  }
}

export function removeRuntimeState(): void {
  rmSync(runtimeStatePath, { force: true });
}
