import { readFileSync } from "node:fs"
import path from "node:path"

import { describe, expect, it } from "vitest"

import { zStreamEventsV1OperatorEventsStreamGetResponse as streamResponseSchema } from "../shared/operator/generated/zod.gen"

const sdkSource = readFileSync(
  path.resolve(import.meta.dirname, "../shared/operator/generated/sdk.gen.ts"),
  "utf8",
)
const typesSource = readFileSync(
  path.resolve(import.meta.dirname, "../shared/operator/generated/types.gen.ts"),
  "utf8",
)

describe("generated operator event stream SDK", () => {
  it("uses the SSE client helper instead of default response parsing", () => {
    const line = sdkSource
      .split("\n")
      .find((entry) =>
        entry.startsWith("export const streamEventsV1OperatorEventsStreamGet"),
      )
    expect(line).toBeDefined()
    expect(line).toContain(".sse.get<")
    expect(line).toContain("ServerSentEventsResult<")
  })

  it("types the stream event payload as an object, not a string", () => {
    const responsesStart = typesSource.indexOf(
      "export type StreamEventsV1OperatorEventsStreamGetResponses",
    )
    expect(responsesStart).toBeGreaterThan(-1)
    const responsesBlock = typesSource.slice(
      responsesStart,
      typesSource.indexOf("};", responsesStart),
    )
    expect(responsesBlock).toMatch(/200:\s*\{[\s\S]*\[key: string\]: unknown/)
    expect(responsesBlock).not.toMatch(/200:\s*string/)
  })

  it("validates stream event payloads as objects in the generated Zod schema", () => {
    expect(streamResponseSchema.safeParse({ n: 1 }).success).toBe(true)
    expect(streamResponseSchema.safeParse("text").success).toBe(false)
  })
})
