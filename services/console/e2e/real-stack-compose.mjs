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
import { rmSync, writeFileSync } from "node:fs"
import { join } from "node:path"

import {
  commandExists,
  readRedisOwnerMarker,
  redisOwnerStillRunning,
  sleep,
  writeRedisOwnerMarker,
} from "./real-stack-nondev.mjs"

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
  extraComposeFiles = [],
}) {
  const files = [
    "-f",
    composeFile,
    ...extraComposeFiles.flatMap((file) => ["-f", file]),
    "--env-file",
    composeEnvFile,
  ]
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
export function startComposeService({
  compose,
  service,
  run,
  cwd,
  env,
  label,
  timeout,
  alreadyRunning,
}) {
  const wasRunning = alreadyRunning ?? composeServiceIsAlreadyRunning(compose, service, { cwd, env })
  try {
    run(compose.program, [...compose.prefix, "up", "-d", service], { cwd, env, label, timeout })
  } catch (error) {
    // Only undo a service this run started. A container can be up before its
    // TCP port accepts connections, so `up -d` may fail on a service that was
    // already running and belongs to another run.
    if (!wasRunning) {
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
    }
    throw error
  }
  return wasRunning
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
 * A fixture-owned Compose override that republishes Redis on loopback only. The
 * base compose file publishes `${REDIS_PORT:-6380}:6379` with no host binding;
 * editing that shared file is out of scope, so a second `-f` overrides the
 * mapping. `!override` replaces the base list instead of appending a second
 * binding to 0.0.0.0.
 */
export function writeRedisLoopbackOverride(stateDir) {
  const overrideFile = join(stateDir, "redis-loopback.override.yml")
  writeFileSync(
    overrideFile,
    [
      "services:",
      "  redis:",
      "    ports: !override",
      '      - "127.0.0.1:${REDIS_PORT:-6380}:6379"',
      "",
    ].join("\n"),
    { mode: 0o600 },
  )
  return overrideFile
}

/**
 * The published mapping must be loopback-only. A base-file binding to 0.0.0.0 or
 * a missing override fails here instead of silently exposing Redis.
 */
export function assertRedisLoopback({ compose, port, cwd, env, fail, log }) {
  const result = spawnSync(compose.program, [...compose.prefix, "port", "redis", "6379"], {
    cwd,
    env,
    encoding: "utf8",
    timeout: 30_000,
  })
  if (result.status !== 0) fail("redis: could not read the published port from compose")
  const lines = (result.stdout ?? "")
    .trim()
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
  if (lines.length === 0) fail("redis: compose reported no published port for 6379")
  for (const line of lines) {
    const separator = line.lastIndexOf(":")
    const host = (separator < 0 ? line : line.slice(0, separator)).replace(/^\[|\]$/g, "")
    if (host !== "127.0.0.1") {
      fail(`redis: published on ${host || "all interfaces"}, not loopback-only on 127.0.0.1:${port}`)
    }
  }
  log(`redis: published loopback-only on 127.0.0.1:${port}`)
}

/**
 * Stop and remove a service this launcher started. A normal teardown leaves no
 * container behind that the next run cannot prove it owns; the caller keeps the
 * ownership marker when removal fails.
 */
export async function stopAndRemoveComposeService({ compose, service, cwd, env, run }) {
  const stopped = await stopComposeService({ compose, service, cwd, env })
  if (!stopped) return { stopped, removed: false }
  try {
    run(compose.program, [...compose.prefix, "rm", "-f", service], {
      cwd,
      env,
      label: `compose rm -f ${service} (fixture teardown)`,
      timeout: 60_000,
    })
  } catch {
    return { stopped, removed: false }
  }
  const removed = composeServiceContainerId(compose, service, { cwd, env, all: true }) === null
  return { stopped, removed }
}

/**
 * Remove this invocation's service container if it exists, running or stopped.
 * Only the invocation's project is touched: a container outside it is never a
 * candidate. The caller has already proven that the recorded owner is gone.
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
 * The refusal text for a Redis container owned by a launcher that is still
 * alive, or null when this run may proceed. A matching launcher pid is this run
 * itself; a dead or recycled launcher pid is a leftover this run may clean.
 */
export function redisOwnershipRefusal(marker, launcherPid) {
  if (!marker) return null
  if (marker.launcherPid === launcherPid) return null
  if (!redisOwnerStillRunning(marker)) return null
  return (
    `redis: this fixture project's redis container is owned by launcher pid ${marker.launcherPid} ` +
    `(state ${marker.stateDir ?? "unknown"}), which is still running; another run owns it. ` +
    "Nothing was stopped. Wait for that run to finish, or stop it first."
  )
}

/**
 * Start the repository's Redis in the invocation's project after clearing that
 * project's own leftover container. Ownership is proven by the launcher marker
 * before anything is stopped: a running container owned by a live launcher is
 * never removed. A foreign listener on the port still fails the run.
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
  owner,
}) {
  const runningId = composeServiceContainerId(compose, "redis", { cwd, env })
  const existingId =
    runningId ?? composeServiceContainerId(compose, "redis", { cwd, env, all: true })
  const marker = readRedisOwnerMarker(owner.markerPath)
  const refusal = redisOwnershipRefusal(marker, owner.launcherPid)
  if (refusal !== null) fail(refusal)
  if (existingId) {
    if (marker === null) {
      fail(
        `redis: this fixture project has a ${runningId ? "running" : "stopped"} redis container ` +
          "but no launcher marker proves who owns it; refusing to remove it. " +
          "Remove it manually only when no other run is using it.",
      )
    }
    removeProjectService({ compose, service: "redis", run, cwd, env, log })
    // Keep the marker if the container is still there: the next run must see the
    // dead owner and retry, not refuse an unowned container.
    if (!composeServiceContainerId(compose, "redis", { cwd, env, all: true })) {
      rmSync(owner.markerPath, { force: true })
    }
  } else if (marker !== null) {
    // A run died between publishing the marker and starting the container.
    rmSync(owner.markerPath, { force: true })
  }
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
  writeRedisOwnerMarker({
    markerPath: owner.markerPath,
    stateDir: owner.stateDirectory,
    project: owner.project,
    pid: owner.launcherPid,
  })
  try {
    startComposeService({
      compose,
      service: "redis",
      run,
      cwd,
      env,
      label: "compose up -d redis",
      timeout: 300_000,
    })
  } catch (error) {
    rmSync(owner.markerPath, { force: true })
    throw error
  }
  return true
}
