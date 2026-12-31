/**
 * Tenant bootstrap and seeding for `real-stack.mjs`.
 *
 * Builds the two provisioned organisations, runs the Auth bootstrap command that
 * writes their PAT files, and seeds the sessions and memories the operator reads
 * use. Split out of the launcher to keep that file inside the file-size gate.
 * Each function receives the launcher's runner so command output is redacted and
 * failures keep the launcher's error shape.
 */
import { chmodSync, existsSync, writeFileSync } from "node:fs"
import { createHash, randomUUID } from "node:crypto"
import { join } from "node:path"

/** The two tenant definitions and the per-run ids the seed step needs. */
export function buildTenants(suffix, stateDir) {
  const definitions = [
    {
      key: "alpha",
      name: "Real Stack Alpha",
      slug: `real-e2e-alpha-${suffix}`,
      email: `alpha-${suffix}@example.com`,
      userName: "Alpha Real Owner",
      agentName: "Alpha Real Agent",
      agentSlug: `alpha-real-agent-${suffix}`,
      patName: "Real Stack Alpha PAT",
    },
    {
      key: "beta",
      name: "Real Stack Beta",
      slug: `real-e2e-beta-${suffix}`,
      email: `beta-${suffix}@example.com`,
      userName: "Beta Real Owner",
      agentName: "Beta Real Agent",
      agentSlug: `beta-real-agent-${suffix}`,
      patName: "Real Stack Beta PAT",
    },
  ]
  return definitions.map((tenant) => ({
    ...tenant,
    patFile: join(stateDir, `${tenant.key}.pat`),
    memoryId: randomUUID(),
    sessionId: randomUUID(),
    sessionExternalId: `ext-${tenant.key}-${suffix}`,
    contentHash: createHash("sha256").update(`${tenant.slug}:${tenant.key}`).digest("hex"),
  }))
}

/** The org, owner and agent ids the bootstrap command prints. */
export function parseBootstrapIds(stdout, fail) {
  const read = (label) => {
    const match = new RegExp(`${label}:\\s+([0-9a-f-]{36})`, "i").exec(stdout)
    if (!match) fail(`bootstrap did not report ${label}`)
    return match[1]
  }
  return { orgId: read("Organization"), userId: read("Owner user"), agentId: read("Agent") }
}

const AUTH_TOKEN_ENV_KEYS = ["IBEX_AUTH_ISSUE_TOKEN", "IBEX_AUTH_LIFECYCLE_TOKEN"]

/**
 * Resolve the Auth service token pair for the bootstrap child.
 *
 * Bootstrap reconciles `ibex_core.service_credentials` from this pair and
 * accepts both values or neither, distinct. Nondev supplies a distinct pair;
 * development supplies neither so reconciliation is skipped.
 */
function bootstrapAuthEnv(auth, fail) {
  const issue = typeof auth?.issueToken === "string" ? auth.issueToken.trim() : ""
  const lifecycle = typeof auth?.lifecycleToken === "string" ? auth.lifecycleToken.trim() : ""
  if (issue === "" && lifecycle === "") return {}
  if (issue === "" || lifecycle === "") {
    fail("bootstrap auth tokens must be set together: IBEX_AUTH_ISSUE_TOKEN and IBEX_AUTH_LIFECYCLE_TOKEN")
    return {}
  }
  if (issue === lifecycle) {
    fail("bootstrap auth tokens must differ: IBEX_AUTH_ISSUE_TOKEN and IBEX_AUTH_LIFECYCLE_TOKEN")
    return {}
  }
  return {
    IBEX_AUTH_ISSUE_TOKEN: issue,
    IBEX_AUTH_LIFECYCLE_TOKEN: lifecycle,
  }
}

/** Bootstrap one tenant and verify the PAT file landed 0600. */
export function bootstrapTenant(tenant, bootstrapDsn, { run, fail, log, repoRoot, auth }) {
  const env = {
    ...process.env,
    POSTGRES_DSN: bootstrapDsn,
    IBEX_BOOTSTRAP_ORG_NAME: tenant.name,
    IBEX_BOOTSTRAP_ORG_SLUG: tenant.slug,
    IBEX_BOOTSTRAP_USER_EMAIL: tenant.email,
    IBEX_BOOTSTRAP_USER_NAME: tenant.userName,
    IBEX_BOOTSTRAP_AGENT_NAME: tenant.agentName,
    IBEX_BOOTSTRAP_AGENT_SLUG: tenant.agentSlug,
    IBEX_BOOTSTRAP_PAT_NAME: tenant.patName,
    IBEX_BOOTSTRAP_PAT_FILE: tenant.patFile,
    IBEX_BOOTSTRAP_ALLOW_SECOND_ORG: "true",
  }
  // Never inherit an ambient service token pair: either this run supplies a
  // distinct pair (nondev) or neither key exists (development). Computed before
  // the spawn so a one-sided pair fails fast rather than starting the command.
  for (const key of AUTH_TOKEN_ENV_KEYS) delete env[key]
  Object.assign(env, bootstrapAuthEnv(auth, fail))
  const stdout = run("go", ["-C", repoRoot, "run", "./services/auth/cmd/bootstrap"], {
    env,
    label: `bootstrap ${tenant.key}`,
    timeout: 300_000,
  })
  const ids = parseBootstrapIds(stdout, fail)
  if (!existsSync(tenant.patFile)) fail(`bootstrap ${tenant.key} did not write its PAT file`)
  chmodSync(tenant.patFile, 0o600)
  log(`tenant ${tenant.key}: bootstrapped org=${ids.orgId} agent=${ids.agentId}`)
  return { ...tenant, ...ids }
}

/** Write the 0600 seed file and run the Python seeder for both tenants. */
export function seedTenants(ownerDsn, tenants, { run, stateDir, apiDir, seedHelper }) {
  const seedFile = join(stateDir, "seed.json")
  writeFileSync(
    seedFile,
    JSON.stringify({
      tenants: tenants.map((tenant) => ({
        key: tenant.key,
        name: tenant.name,
        orgId: tenant.orgId,
        agentId: tenant.agentId,
        memoryId: tenant.memoryId,
        sessionId: tenant.sessionId,
        sessionExternalId: tenant.sessionExternalId,
        contentHash: tenant.contentHash,
      })),
    }),
    { mode: 0o600 },
  )
  chmodSync(seedFile, 0o600)
  run("uv", ["run", "--directory", apiDir, "python", seedHelper], {
    env: {
      ...process.env,
      IBEX_REAL_OWNER_DSN: ownerDsn,
      IBEX_REAL_SEED_FILE: seedFile,
    },
    label: "seed tenants",
    timeout: 300_000,
  })
}
