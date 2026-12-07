/**
 * Compose front-end resolution and service lifecycle for `real-stack.mjs`.
 *
 * Ownership rule: when this fixture cannot prove it owns a container or a
 * marker, it refuses to act and reports why. It never deletes, stops, or claims
 * a resource on a guess: an unprovable `compose ps` is `unknown`, an
 * unvalidated marker is `unknown`, and both are fail-closed.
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
  REDIS_OWNER_MARKER_ABSENT,
  REDIS_OWNER_MARKER_UNKNOWN,
  REDIS_OWNER_MARKER_VALID,
  commandExists,
  readRedisOwnerMarker,
  redisOwnerStillRunning,
  sleep,
  writeRedisOwnerMarker,
} from "./real-stack-nondev.mjs"

// Compose feature floor for `!override` in the Redis loopback override file.
// `!override` first shipped in Compose 2.24.4, so an earlier 2.24.x parses the
// file and then rejects the tag. The floor is enforced only for an invocation
// that carries the loopback override, never for a plain `compose up`.
const COMPOSE_FEATURE_FLOOR = [2, 24, 4]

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

function parseVersionTuple(text) {
  const match = /(\d+)\.(\d+)\.(\d+)/.exec(text)
  return match ? [Number(match[1]), Number(match[2]), Number(match[3])] : null
}

function versionAtLeast(actual, minimum) {
  for (let index = 0; index < minimum.length; index += 1) {
    if (actual[index] > minimum[index]) return true
    if (actual[index] < minimum[index]) return false
  }
  return true
}

// Probe the front-end version because `!override` needs Compose 2.24.4+. An
// unparsable version is unknown, not "probably fine"; the caller refuses.
function composeVersionCheck(program, args) {
  const result = spawnSync(program, args, { encoding: "utf8", timeout: 30_000 })
  if (result.error) {
    return { ok: false, reason: `${program} ${args.join(" ")} failed: ${result.error.message}` }
  }
  const version = parseVersionTuple(`${result.stdout ?? ""}\n${result.stderr ?? ""}`)
  if (!version) {
    return { ok: false, reason: `could not parse the Compose version from ${program}` }
  }
  if (!versionAtLeast(version, COMPOSE_FEATURE_FLOOR)) {
    return {
      ok: false,
      reason:
        `Compose ${version.join(".")} is below the required ${COMPOSE_FEATURE_FLOOR.join(".")}; ` +
        "the Redis loopback override needs `!override`",
    }
  }
  return { ok: true, version }
}

function dockerComposeInvocation(files, project, requireOverrideFeature) {
  if (
    commandExists("docker") &&
    commandSucceeds("docker", ["compose", "version"]) &&
    commandSucceeds("docker", ["info"])
  ) {
    // Only the loopback override needs the feature floor. A plain `compose up`
    // (the development profile's PostgreSQL) must keep working on any Compose
    // the repository already supported, so the version is not probed at all.
    if (requireOverrideFeature) {
      const version = composeVersionCheck("docker", ["compose", "version", "--short"])
      if (!version.ok) {
        return { invocation: null, failure: `Docker Compose is unusable for this fixture: ${version.reason}` }
      }
    }
    return {
      invocation: {
        program: "docker",
        prefix: composeInvocationPrefix(["compose"], files, project),
        inspect: ["docker"],
      },
      failure: null,
    }
  }
  return { invocation: null, failure: null }
}

function podmanComposeInvocation(files, environ, project, requireOverrideFeature) {
  if (commandExists("podman") && commandSucceeds("podman", ["compose", "version"])) {
    const engine = podmanEngine(environ)
    if (requireOverrideFeature) {
      const version = composeVersionCheck(engine[0], [
        ...engine.slice(1),
        "compose",
        "version",
        "--short",
      ])
      if (!version.ok) {
        return { invocation: null, failure: `Podman Compose is unusable for this fixture: ${version.reason}` }
      }
    }
    return {
      invocation: {
        program: engine[0],
        prefix: composeInvocationPrefix([...engine.slice(1), "compose"], files, project),
        inspect: [...engine],
      },
      failure: null,
    }
  }
  if (commandExists("podman-compose")) {
    // No version gate here: the discriminated container lookup makes an
    // unsupported `ps` invocation fail closed at the point of use.
    return {
      invocation: {
        program: "podman-compose",
        prefix: composeInvocationPrefix([], files, project),
        inspect: ["podman"],
      },
      failure: null,
    }
  }
  return { invocation: null, failure: null }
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
  // The feature floor applies only to an invocation that carries the loopback
  // override. The development profile passes none, so it is never gated on the
  // Compose version.
  const requireOverrideFeature = extraComposeFiles.length > 0

  if (requested === "docker") {
    const { invocation, failure } = dockerComposeInvocation(files, project, requireOverrideFeature)
    if (!invocation) fail(failure ?? "IBEX_RUNTIME=docker but Docker Compose v2 is unavailable")
    return invocation
  }
  if (requested === "podman") {
    const { invocation, failure } = podmanComposeInvocation(
      files,
      environ,
      project,
      requireOverrideFeature,
    )
    if (!invocation) fail(failure ?? "IBEX_RUNTIME=podman but Podman Compose is unavailable")
    return invocation
  }

  const docker = dockerComposeInvocation(files, project, requireOverrideFeature)
  if (docker.invocation) return docker.invocation
  const podman = podmanComposeInvocation(files, environ, project, requireOverrideFeature)
  if (podman.invocation) return podman.invocation
  const failures = [docker.failure, podman.failure].filter(Boolean)
  fail(
    failures.length > 0
      ? `no usable container runtime: ${failures.join("; ")}`
      : "no supported container runtime found; install Docker Compose v2 or Podman + podman-compose",
  )
}

export const CONTAINER_LOOKUP_FOUND = "found"
export const CONTAINER_LOOKUP_EMPTY = "empty"
export const CONTAINER_LOOKUP_UNKNOWN = "unknown"

/**
 * Resolve the container for a service in this fixture's Compose project as a
 * discriminated result:
 *   { state: "found", id } | { state: "empty" } | { state: "unknown", reason }
 * `all: true` includes stopped containers, so a hard-killed run's detached Redis
 * is recognised as this project's own leftover instead of a foreign listener.
 * A failed, timed-out, or unparsable `compose ps` is `unknown`; callers must not
 * read that as "no container" and free the resource for a second launcher.
 */
export function lookupComposeServiceContainer(compose, service, { cwd, env, all = false }) {
  const args = [...compose.prefix, "ps", ...(all ? ["-a"] : []), "-q", service]
  const result = spawnSync(compose.program, args, {
    cwd,
    env,
    encoding: "utf8",
    timeout: 30_000,
  })
  if (result.error) {
    return { state: CONTAINER_LOOKUP_UNKNOWN, reason: result.error.message }
  }
  if (result.status !== 0) {
    const tail = (result.stderr ?? "").trim().slice(-300)
    return {
      state: CONTAINER_LOOKUP_UNKNOWN,
      reason: `compose ps exited ${result.status}${tail ? `: ${tail}` : ""}`,
    }
  }
  const stdout = (result.stdout ?? "").trim()
  if (stdout === "") return { state: CONTAINER_LOOKUP_EMPTY }
  const match = /(?:^|\n)([0-9a-f]{12,64})(?:\r?\n|$)/.exec(stdout)
  if (!match) {
    return {
      state: CONTAINER_LOOKUP_UNKNOWN,
      reason: `compose ps returned unrecognised output: ${JSON.stringify(stdout.slice(0, 120))}`,
    }
  }
  return { state: CONTAINER_LOOKUP_FOUND, id: match[1] }
}

function unknownLookupError(service, lookup, state = "is running") {
  return new Error(
    `compose: could not prove whether ${service} ${state} (${lookup.reason}); ` +
      "refusing to start or clean up on a guess",
  )
}

/** Whether this project already has the service container running. */
export function composeServiceIsAlreadyRunning(compose, service, { cwd, env }) {
  const lookup = lookupComposeServiceContainer(compose, service, { cwd, env })
  if (lookup.state === CONTAINER_LOOKUP_UNKNOWN) throw unknownLookupError(service, lookup)
  return lookup.state === CONTAINER_LOOKUP_FOUND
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
  log = () => {},
}) {
  // `all: true` sees a stopped container that the running-only lookup reports as
  // empty. A container that already exists belongs to someone else even when it
  // is stopped, so a failed start must never remove it.
  const before = lookupComposeServiceContainer(compose, service, { cwd, env, all: true })
  if (before.state === CONTAINER_LOOKUP_UNKNOWN) throw unknownLookupError(service, before, "exists")
  const preexisting = before.state === CONTAINER_LOOKUP_FOUND
  const wasRunning = alreadyRunning ?? composeServiceIsAlreadyRunning(compose, service, { cwd, env })
  try {
    run(compose.program, [...compose.prefix, "up", "-d", service], { cwd, env, label, timeout })
  } catch (error) {
    // Only undo a service this run started. A container can be up before its
    // TCP port accepts connections, so `up -d` may fail on a service that was
    // already running and belongs to another run.
    if (!wasRunning) {
      // Stop *and* remove: `up -d` can create the container and then fail, so a
      // stop alone would leave a stopped container this run cannot prove it owns
      // while the caller drops the owner marker. Both actions are best effort;
      // the caller keeps the marker whenever the container may remain.
      //
      // A container that predates this call was not created by this run: stop it
      // back to its previous state, but never `rm -f` it.
      if (preexisting) {
        log(
          `${service}: the failed start left a container this run did not create; ` +
            "stopping it but not removing it",
        )
      }
      const cleanup = preexisting
        ? [["stop", service]]
        : [
            ["stop", service],
            ["rm", "-f", service],
          ]
      for (const args of cleanup) {
        try {
          run(compose.program, [...compose.prefix, ...args], {
            cwd,
            env,
            label: `compose ${args.join(" ")} ${service} (startup cleanup)`,
            timeout: 60_000,
          })
        } catch {
          // The start error is the one that explains the failure.
        }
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
 * Inspect the running container's network configuration. `compose port` is not
 * used: some front-ends (notably podman-compose 1.5.0) print only the host port,
 * which cannot prove the binding. A failed inspect, or one whose JSON cannot be
 * parsed, is `unknown` and the caller fails closed.
 */
function inspectContainerPorts({ compose, id, cwd, env }) {
  const inspect = compose.inspect ?? [compose.program]
  const [program, ...baseArgs] = inspect
  const result = spawnSync(
    program,
    [...baseArgs, "inspect", "--format", "{{json .NetworkSettings.Ports}}", id],
    { cwd, env, encoding: "utf8", timeout: 30_000 },
  )
  if (result.error) return { state: "unknown", reason: result.error.message }
  if (result.status !== 0) {
    return {
      state: "unknown",
      reason: `inspect exited ${result.status}: ${(result.stderr ?? "").trim().slice(-300)}`,
    }
  }
  try {
    return { state: "ok", ports: JSON.parse(result.stdout) }
  } catch {
    return { state: "unknown", reason: "inspect returned unparsable JSON" }
  }
}

/**
 * The published mapping must be loopback-only. The container's network
 * configuration is inspected directly; a base-file binding to 0.0.0.0, a missing
 * override, or an unreadable/unparsable result fails here instead of silently
 * exposing Redis.
 */
export function assertRedisLoopback({ compose, port, cwd, env, fail, log }) {
  const lookup = lookupComposeServiceContainer(compose, "redis", { cwd, env })
  if (lookup.state === CONTAINER_LOOKUP_UNKNOWN) {
    fail(
      `redis: cannot prove the published binding because the container lookup is unknown ` +
        `(${lookup.reason}); refusing to continue`,
    )
  }
  if (lookup.state === CONTAINER_LOOKUP_EMPTY) {
    fail("redis: no running redis container to verify; refusing to assume it is loopback-only")
  }
  const inspected = inspectContainerPorts({ compose, id: lookup.id, cwd, env })
  if (inspected.state === "unknown") {
    fail(
      `redis: cannot read the container's network configuration (${inspected.reason}); ` +
        "refusing to assume the published port is loopback-only",
    )
  }
  const bindings = inspected.ports?.["6379/tcp"]
  if (!Array.isArray(bindings) || bindings.length === 0) {
    fail("redis: the container publishes no 6379/tcp mapping; the loopback override is not in effect")
  }
  for (const binding of bindings) {
    const host = typeof binding?.HostIp === "string" ? binding.HostIp : ""
    if (host !== "127.0.0.1") {
      fail(`redis: published on ${host || "all interfaces"}, not loopback-only on 127.0.0.1:${port}`)
    }
    if (String(binding?.HostPort ?? "") !== String(port)) {
      fail(
        `redis: published on host port ${binding?.HostPort || "unknown"}, expected ${port}; ` +
          "the loopback override did not apply",
      )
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
  const after = lookupComposeServiceContainer(compose, service, { cwd, env, all: true })
  if (after.state === CONTAINER_LOOKUP_UNKNOWN) {
    // Cannot prove removal, so do not report success: the caller keeps the
    // ownership marker and the next run can retry.
    return { stopped, removed: false, reason: after.reason }
  }
  return { stopped, removed: after.state === CONTAINER_LOOKUP_EMPTY }
}

/**
 * Remove this invocation's service container if it exists, running or stopped.
 * Only the invocation's project is touched: a container outside it is never a
 * candidate. The caller has already proven that the recorded owner is gone.
 * Returns the post-removal lookup state so the caller can keep the ownership
 * marker unless an empty result proves the container is gone.
 */
function removeProjectService({ compose, service, run, cwd, env, log }) {
  const before = lookupComposeServiceContainer(compose, service, { cwd, env, all: true })
  if (before.state !== CONTAINER_LOOKUP_FOUND) return before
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
      // The lookup that follows reports a leftover that would not go away.
    }
  }
  return lookupComposeServiceContainer(compose, service, { cwd, env, all: true })
}

/**
 * The refusal text for a Redis owner marker this run may not act on, or null
 * when the marker proves the recorded owner is gone (or is this run). An
 * unreadable or invalid marker is `unknown`: refuse and name the file instead of
 * guessing that its owner is dead.
 */
export function redisOwnershipRefusal(markerState, launcherPid) {
  if (markerState.state === REDIS_OWNER_MARKER_ABSENT) return null
  if (markerState.state === REDIS_OWNER_MARKER_UNKNOWN) {
    return (
      `redis: ${markerState.path} exists but cannot be validated (${markerState.reason}); ` +
      "refusing to start or remove a container whose owner cannot be proven. " +
      "Remove the file only when no run is using it."
    )
  }
  const marker = markerState.marker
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
  const running = lookupComposeServiceContainer(compose, "redis", { cwd, env })
  if (running.state === CONTAINER_LOOKUP_UNKNOWN) {
    fail(
      `redis: could not prove whether this fixture project's redis is running ` +
        `(${running.reason}); refusing to start on a guess`,
    )
  }
  const all = lookupComposeServiceContainer(compose, "redis", { cwd, env, all: true })
  if (all.state === CONTAINER_LOOKUP_UNKNOWN) {
    fail(
      `redis: could not prove whether this fixture project has a redis container ` +
        `(${all.reason}); refusing to remove or claim one on a guess`,
    )
  }
  const runningId = running.state === CONTAINER_LOOKUP_FOUND ? running.id : null
  const existingId = all.state === CONTAINER_LOOKUP_FOUND ? all.id : null

  const markerState = readRedisOwnerMarker(owner.markerPath)
  const refusal = redisOwnershipRefusal(markerState, owner.launcherPid)
  if (refusal !== null) fail(refusal)

  if (existingId) {
    if (markerState.state !== REDIS_OWNER_MARKER_VALID) {
      fail(
        `redis: this fixture project has a ${runningId ? "running" : "stopped"} redis container ` +
          "but no valid launcher marker proves who owns it; refusing to remove it. " +
          "Remove it manually only when no other run is using it.",
      )
    }
    const after = removeProjectService({ compose, service: "redis", run, cwd, env, log })
    if (after.state === CONTAINER_LOOKUP_EMPTY) {
      rmSync(owner.markerPath, { force: true })
    } else if (after.state === CONTAINER_LOOKUP_UNKNOWN) {
      // Keep the marker: the next run must retry, not meet an unowned container.
      fail(
        `redis: could not prove this fixture project's leftover redis container was removed ` +
          `(${after.reason}); keeping the owner marker and refusing to continue`,
      )
    } else {
      // Keep the marker if the container is still there: the next run must see
      // the dead owner and retry, not refuse an unowned container.
      log("redis: the leftover redis container is still present; keeping the owner marker")
    }
  } else if (markerState.state === REDIS_OWNER_MARKER_VALID) {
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
  const runningNow = lookupComposeServiceContainer(compose, "redis", { cwd, env })
  if (runningNow.state === CONTAINER_LOOKUP_UNKNOWN) {
    fail(
      `redis: could not prove whether the compose redis service started in another run ` +
        `(${runningNow.reason}); refusing to start on a guess`,
    )
  }
  if (runningNow.state === CONTAINER_LOOKUP_FOUND) {
    fail(
      `redis: the compose redis service is already running on port ${redisPort} but this run did not start it; ` +
        "stop it (compose stop redis) and retry",
    )
  }
  try {
    writeRedisOwnerMarker({
      markerPath: owner.markerPath,
      stateDir: owner.stateDirectory,
      project: owner.project,
      pid: owner.launcherPid,
    })
  } catch (error) {
    if (error?.code !== "EEXIST") throw error
    // Two launchers raced here. The exclusive create means only one owns the
    // marker; an existing marker is another owner until its pid is proven dead.
    const raced = readRedisOwnerMarker(owner.markerPath)
    const racedRefusal = redisOwnershipRefusal(raced, owner.launcherPid)
    if (racedRefusal !== null) fail(racedRefusal)
    const ownedByThisRun =
      raced.state === REDIS_OWNER_MARKER_VALID && raced.marker.launcherPid === owner.launcherPid
    if (raced.state === REDIS_OWNER_MARKER_VALID && !redisOwnerStillRunning(raced.marker)) {
      rmSync(owner.markerPath, { force: true })
      writeRedisOwnerMarker({
        markerPath: owner.markerPath,
        stateDir: owner.stateDirectory,
        project: owner.project,
        pid: owner.launcherPid,
      })
    } else if (!ownedByThisRun) {
      fail(
        `redis: ${owner.markerPath} was claimed by another launcher while this run was starting; ` +
          "refusing to start a second container",
      )
    }
  }
  try {
    startComposeService({
      compose,
      service: "redis",
      run,
      cwd,
      env,
      label: "compose up -d redis",
      timeout: 300_000,
      log,
    })
  } catch (error) {
    // Keep the marker whenever a container may remain: only an empty lookup
    // proves the failed start left nothing behind.
    const after = lookupComposeServiceContainer(compose, "redis", { cwd, env, all: true })
    if (after.state === CONTAINER_LOOKUP_EMPTY) {
      rmSync(owner.markerPath, { force: true })
    } else {
      log(
        "redis: keeping the owner marker after a failed start; " +
          (after.state === CONTAINER_LOOKUP_UNKNOWN
            ? `the container lookup is unknown (${after.reason})`
            : "a container may remain"),
      )
    }
    throw error
  }
  return true
}
