import { readFileSync } from "node:fs"
import path from "node:path"

import { describe, expect, it } from "vitest"

const sdkSource = readFileSync(
  path.resolve(import.meta.dirname, "../shared/operator/generated/sdk.gen.ts"),
  "utf8",
)

describe("generated operator event stream SDK", () => {
  it("uses the SSE client helper instead of default response parsing", () => {
    const line = sdkSource
      .split("\n")
      .find((entry) => entry.startsWith("export const streamEventsV1OperatorEventsStreamGet"))
    expect(line).toBeDefined()
    expect(line).toContain(".sse.get<")
    expect(line).toContain("ServerSentEventsResult<")
  })
})
