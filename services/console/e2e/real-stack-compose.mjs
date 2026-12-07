/**
 * Compose front-end resolution and service lifecycle for `real-stack.mjs`.
 *
 * The launcher resolves one Compose invocation per service. The fixture-owned
 * Redis invocation pins its own project, so a hard-killed run can recognise and
 * remove its own leftover container without touching a container outside the
 * project; the PostgreSQL invocation keeps the compose file's default project.
 * Split out of `real-stack.mjs` to keep that file inside the file-size gate.
 */
import { spawnSync } from "node:child_process"

import { commandExists, sleep } from "./real-stack-nondev.mjs"

function commandSucceeds(command, args) {
  return spawnSync(command, args, { encoding: "utf8", stdio: "ignore" }).status === 0
}

// Mirror infra/scripts/dev-tool.sh `podman_engine`: a rootless install uses
// plain `podman`; a rootful store is reached with `sudo -n podman`.
function podmanEngine(environ) {
  if (environ.IBEX_PODMAN_SUDO === "1") return ["sudo", "-n", "podman"]
  const rootless = spawnSync("podman", ["info", "--format", "{{.Host.Security.Rootless}}"], {
    encoding: "utf8",
  })
  if (rootless.status === 0 && rootless.stdout.trim() === "true") {
    const rootful = spawnSync(
      "sudo",
      ["-n", "podman", "info", "--format", "{{.Host.Security.Rootless}}"],
      { encoding: "utf8" },
    )
    if (rootful.status === 0 && rootful.stdout.trim() === "false") return ["sudo", "-n", "podman"]
  }
  return ["podman"]
}

/**
 * Build the compose argument prefix. `project` is optional: only a
 * fixture-owned service passes one, so every other service keeps the project
 * Compose derives from the compose file (`test-postgres-1` for this file) and
 * the `infra/scripts/*` psql fallbacks keep resolving.
 */
export function composeInvocationPrefix(base, files, project) {
  return [...base, ...(project ? ["-p", project] : []), ...files]
}

function dockerComposeInvocation(files, project) {
  if (
    commandExists("docker") &&
    commandSucceeds("docker", ["compose", "version"]) &&
    commandSucceeds("docker", ["info"])
  ) {
    return { program: "docker", prefix: composeInvocationPrefix(["compose"], files, project) }
  }
  return null
}

function podmanComposeInvocation(files, environ, project) {
  if (commandExists("podman") && commandSucceeds("podman", ["compose", "version"])) {
    const engine = podmanEngine(environ)
    return {
      program: engine[0],
      prefix: composeInvocationPrefix([...engine.slice(1), "compose"], files, project),
    }
  }
  if (commandExists("podman-compose")) {
    return { program: "podman-compose", prefix: composeInvocationPrefix([], files, project) }
  }
  return null
}

/**
 * Resolve the compose front-end the way infra/scripts/dev-tool.sh does, pinning
 * the test compose file and env file plus an optional project. The project is
 * per invocation: the fixture-owned Redis pins one so a hard-killed run
 * recognises its own detached container, while PostgreSQL passes none and keeps
 * the default `test-*` project. An explicit IBEX_RUNTIME wins: when it names
 * docker or podman, that front-end is chosen first instead of picking Docker
 * merely because it happens to be installed.
 */
export function resolveComposeInvocation({
  environ,
  fail,
  composeFile,
  composeEnvFile,
  project,
}) {
  const files = ["-f", composeFile, "--env-file", composeEnvFile]
  const requested = (environ.IBEX_RUNTIME ?? "auto").trim().toLowerCase()

  if (requested === "docker") {
    const invocation = dockerComposeInvocation(files, project)
    if (!invocation) fail("IBEX_RUNTIME=docker but Docker Compose v2 is unavailable")
    return invocation
  }
  if (requested === "podman") {
    const invocation = podmanComposeInvocation(files, environ, project)
    if (!invocation) fail("IBEX_RUNTIME=podman but Podman Compose is unavailable")
    return invocation
  }

  const docker = dockerComposeInvocation(files, project)
  if (docker) return docker
  const podman = podmanComposeInvocation(files, environ, project)
  if (podman) return podman
  fail("no supported container runtime found; install Docker Compose v2 or Podman + podman-compose")
}

/**
 * The container id for a service in this fixture's Compose project, or null.
 * `all: true` includes stopped containers, so a hard-killed run's detached Redis
 * is recognised as this project's own leftover instead of a foreign listener.
 */
export function composeServiceContainerId(compose, service, { cwd, env, all = false }) {
  const args = [...compose.prefix, "ps", ...(all ? ["-a"] : []), "-q", service]
  const result = spawnSync(compose.program, args, {
    cwd,
    env,
    encoding: "utf8",
    timeout: 30_000,
  })
  if (result.status !== 0) return null
  const match = /(?:^|\n)([0-9a-f]{12,64})(?:\r?\n|$)/.exec(result.stdout ?? "")
  return match ? match[1] : null
}

/** Whether this project already has the service container running. */
export function composeServiceIsAlreadyRunning(compose, service, { cwd, env }) {
  return composeServiceContainerId(compose, service, { cwd, env }) !== null
}

/**
 * `compose up -d <service>`, undoing only this service on a failed start.
 * Returns whether the service was already running before the call, so the
 * launcher owns only what it started.
 */
export function startComposeService({ compose, service, run, cwd, env, label, timeout }) {
  const alreadyRunning = composeServiceIsAlreadyRunning(compose, service, { cwd, env })
  try {
    run(compose.program, [...compose.prefix, "up", "-d", service], { cwd, env, label, timeout })
  } catch (error) {
    try {
      run(compose.program, [...compose.prefix, "stop", service], {
        cwd,
        env,
        label: `compose stop ${service} (startup cleanup)`,
        timeout: 60_000,
      })
    } catch {
      // The start error is the one that explains the failure.
    }
    throw error
  }
  return alreadyRunning
}

/** Stop this project's service container, retrying once. Returns whether it stopped. */
export async function stopComposeService({ compose, service, cwd, env, timeoutMs = 30_000 }) {
  let stopped = false
  for (let attempt = 1; attempt <= 2 && !stopped; attempt += 1) {
    const result = spawnSync(compose.program, [...compose.prefix, "stop", service], {
      cwd,
      env,
      encoding: "utf8",
      timeout: timeoutMs,
    })
    stopped = result.status === 0
    if (!stopped && attempt === 1) await sleep(2_000)
  }
  return stopped
}

/**
 * Remove this invocation's service container if it exists, running or stopped.
 * Only the invocation's project is touched: a container outside it is never a
 * candidate.
 */
function removeProjectService({ compose, service, run, cwd, env, log }) {
  if (!composeServiceContainerId(compose, service, { cwd, env, all: true })) return false
  log(`redis: removing this fixture project's leftover ${service} container`)
  for (const args of [
    ["stop", service],
    ["rm", "-f", service],
  ]) {
    try {
      run(compose.program, [...compose.prefix, ...args], {
        cwd,
        env,
        label: `compose ${args.join(" ")} (stale fixture)`,
        timeout: 60_000,
      })
    } catch {
      // The port check that follows reports a leftover that would not go away.
    }
  }
  return true
}

/**
 * Start the repository's Redis in the invocation's project after clearing that
 * project's own leftover container. A foreign listener on the port still fails
 * the run: a developer's Redis would silently receive this run's session keys.
 * Returns false when shutdown latched before the container started.
 */
export async function startFixtureRedis({
  compose,
  redisPort,
  cwd,
  env,
  run,
  log,
  fail,
  portIsListening,
  isShuttingDown,
}) {
  removeProjectService({ compose, service: "redis", run, cwd, env, log })
  if (isShuttingDown()) return false
  if (await portIsListening("127.0.0.1", redisPort)) {
    fail(
      `redis: 127.0.0.1:${redisPort} is already in use and this run did not start it; ` +
        `stop the listener on port ${redisPort} (lsof -iTCP:${redisPort} -sTCP:LISTEN) and retry`,
    )
  }
  // The probe above is the last await before the container starts. If teardown
  // latched while it was pending, stop here instead of running `compose up -d`.
  if (isShuttingDown()) return false
  if (composeServiceIsAlreadyRunning(compose, "redis", { cwd, env })) {
    fail(
      `redis: the compose redis service is already running on port ${redisPort} but this run did not start it; ` +
        "stop it (compose stop redis) and retry",
    )
  }
  startComposeService({
    compose,
    service: "redis",
    run,
    cwd,
    env,
    label: "compose up -d redis",
    timeout: 300_000,
  })
  return true
}
