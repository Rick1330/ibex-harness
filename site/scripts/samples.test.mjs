import assert from "node:assert/strict"
import { test } from "node:test"
import { ownValue, requiredSample } from "../app/data/samples.ts"

test("only explicit fixture fields can be read", () => {
  const fields = { count: 0, active: false }
  assert.equal(requiredSample(ownValue(fields, "count")), 0)
  assert.equal(requiredSample(ownValue(fields, "active")), false)
  for (const key of ["constructor", "__proto__", "missing"]) {
    assert.throws(() => requiredSample(ownValue(fields, key)), /Missing sample data/)
  }
})
