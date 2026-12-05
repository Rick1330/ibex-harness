import test, { after } from "node:test"
import assert from "node:assert/strict"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"

import {
  STATE_DIR_MARKER,
  claimStateDir,
  databaseIsStillStarting,
  parseDsnHost,
} from "./real-stack.mjs"

const scratch = mkdtempSync(join(tmpdir(), "ibex-real-stack-unit-"))
after(() => rmSync(scratch, { recursive: true, force: true }))

test("parseDsnHost reads a host and port from a plain DSN", () => {
  assert.deepEqual(parseDsnHost("postgres://ibex:ibex@127.0.0.1:5433/ibex_test?sslmode=disable"), {
    host: "127.0.0.1",
    port: 5433,
  })
})

test("parseDsnHost strips the asyncpg driver prefix", () => {
  assert.deepEqual(parseDsnHost("postgresql+asyncpg://ibex:ibex@db.internal:6543/ibex"), {
    host: "db.internal",
    port: 6543,
  })
})

test("parseDsnHost defaults the port to 5432 when the DSN omits it", () => {
  assert.deepEqual(parseDsnHost("postgres://ibex:ibex@db.internal/ibex"), {
    host: "db.internal",
    port: 5432,
  })
})

test("parseDsnHost strips the brackets an IPv6 hostname carries", () => {
  assert.deepEqual(parseDsnHost("postgres://ibex:ibex@[::1]:5555/ibex"), {
    host: "::1",
    port: 5555,
  })
  assert.deepEqual(parseDsnHost("postgres://ibex:ibex@[2001:db8::1]/ibex"), {
    host: "2001:db8::1",
    port: 5432,
  })
})

test("claimStateDir creates and owns a directory when none is supplied", () => {
  const claimed = claimStateDir(undefined, scratch)
  assert.equal(claimed.owned, true)
  assert.equal(existsSync(join(claimed.dir, STATE_DIR_MARKER)), true)
  assert.equal(claimed.dir.startsWith(scratch), true)
})

test("claimStateDir creates and owns a supplied directory that does not exist yet", () => {
  const target = join(scratch, "nested", "absent")
  const claimed = claimStateDir(target)
  assert.equal(claimed.dir, target)
  assert.equal(claimed.owned, true)
  assert.equal(existsSync(join(target, STATE_DIR_MARKER)), true)
})

test("claimStateDir never claims a pre-existing directory without the marker", () => {
  const target = join(scratch, "caller-owned")
  mkdirSync(target, { recursive: true })
  const keep = join(target, "keep.txt")
  writeFileSync(keep, "leave me alone\n")
  const claimed = claimStateDir(target)
  assert.equal(claimed.dir, target)
  assert.equal(claimed.owned, false)
  assert.equal(existsSync(join(target, STATE_DIR_MARKER)), false)
  assert.equal(readFileSync(keep, "utf8"), "leave me alone\n")
})

test("claimStateDir adopts a supplied directory that carries its marker", () => {
  const target = join(scratch, "fixture-owned")
  mkdirSync(target, { recursive: true })
  writeFileSync(join(target, STATE_DIR_MARKER), `${STATE_DIR_MARKER}\n`)
  const claimed = claimStateDir(target)
  assert.equal(claimed.owned, true)
})

test("claimStateDir does not adopt a directory with a foreign marker value", () => {
  const target = join(scratch, "foreign-marker")
  mkdirSync(target, { recursive: true })
  writeFileSync(join(target, STATE_DIR_MARKER), "someone-else\n")
  assert.equal(claimStateDir(target).owned, false)
})

test("databaseIsStillStarting recognises a not-ready connection", () => {
  for (const message of [
    "dial tcp 127.0.0.1:5433: connect: connection refused",
    "connection reset by peer",
    "the database system is starting up",
    "could not connect to server",
  ]) {
    assert.equal(databaseIsStillStarting(message), true, message)
  }
})

test("databaseIsStillStarting does not treat a real SQL error as transient", () => {
  for (const message of ["syntax error at or near \"SELEC\"", "permission denied for table agents"]) {
    assert.equal(databaseIsStillStarting(message), false, message)
  }
})
