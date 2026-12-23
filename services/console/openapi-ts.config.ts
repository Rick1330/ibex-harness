import { readFileSync } from "node:fs"
import path from "node:path"

import type { Plugins } from "@hey-api/openapi-ts"

type ObjectResolverContext = Parameters<
  NonNullable<Plugins.Zod.Resolvers["object"]>
>[0]
type StringResolverContext = Parameters<
  NonNullable<Plugins.Zod.Resolvers["string"]>
>[0]
type UnionResolverContext = Parameters<
  NonNullable<Plugins.Zod.Resolvers["union"]>
>[0]

const here = import.meta.dirname
const specPath = path.resolve(here, "../api/openapi.snapshot.json")
const outputPath = path.resolve(
  process.env.IBEX_CONSOLE_GENERATED_OUTPUT ??
    path.join(here, "shared/operator/generated"),
)
type SchemaObject = Record<string, unknown>
type ResponseObject = {
  content?: Record<string, SchemaObject>
  [key: string]: unknown
}

function normalizeResponseMediaTypes(response: ResponseObject): ResponseObject {
  const content = response?.content
  if (
    typeof content !== "object" ||
    content === null ||
    !("text/event-stream" in content)
  ) {
    return response
  }
  // Drop legacy JSON content for generator input only when the response
  // also documents an SSE media type, so the generated SDK keeps using
  // SSE instead of JSON parsing. The committed snapshot retains the
  // legacy media type for the additive api-breaking gate.
  response.content = Object.fromEntries(
    Object.entries(content).filter(
      ([mediaType]) => mediaType === "text/event-stream",
    ),
  )
  return response
}

function normalizeOperationResponses(operation: Record<string, unknown>): void {
  const responses = operation?.responses
  if (typeof responses !== "object" || responses === null) return
  const responseEntries = responses as Record<string, ResponseObject>
  for (const [status, response] of Object.entries(responseEntries)) {
    responseEntries[status] = normalizeResponseMediaTypes(response)
  }
}

function normalizeStreamingMediaTypes(spec: {
  paths?: Record<string, Record<string, Record<string, unknown>>>
}) {
  for (const item of Object.values(spec.paths ?? {})) {
    for (const operation of Object.values(item ?? {})) {
      normalizeOperationResponses(operation)
    }
  }
  return spec
}

const spec = normalizeStreamingMediaTypes(
  JSON.parse(readFileSync(specPath, "utf8")),
)

// Only the live operator endpoints consumed by the Console are generated. The
// filter names every method/path pair rather than restating schemas so the
// committed OpenAPI snapshot remains the only contract source.
const operations: string[] = []
for (const [routePath, item] of Object.entries<Record<string, unknown>>(
  spec.paths ?? {},
)) {
  if (!routePath.startsWith("/v1/operator/")) continue
  for (const method of Object.keys(item ?? {})) {
    if (["get", "post", "put", "patch", "delete"].includes(method)) {
      operations.push(`${method.toUpperCase()} ${routePath}`)
    }
  }
}

function codepointLengthRefine(
  ctx: StringResolverContext,
  operator: ">=" | "<=",
  limit: number,
) {
  const { $ } = ctx
  const length = $("Array").attr("from").call($("value")).attr("length")
  const predicate = $.func()
    .arrow()
    .param("value")
    .do($.return($.binary(length, operator, $.literal(limit))))
  return ctx.chain.current.attr("refine").call(predicate)
}

function minimumRefine(ctx: UnionResolverContext, minimum: number) {
  const { $ } = ctx
  const predicate = $.func()
    .arrow()
    .param("value")
    .do($.return($.binary($("value"), ">=", $.literal(minimum))))
  return ctx.chain.current.attr("refine").call(predicate)
}

export default {
  input: spec,
  output: {
    path: outputPath,
    tsConfigPath: null,
  },
  parser: {
    filters: {
      operations: { include: operations },
    },
  },
  plugins: [
    "@hey-api/client-fetch",
    "@hey-api/typescript",
    "@hey-api/sdk",
    {
      name: "zod",
      definitions: true,
      dates: { offset: true },
      $resolvers: {
        object(ctx: ObjectResolverContext) {
          const base = ctx.nodes.base(ctx)
          // Only objects that explicitly declare additionalProperties: false
          // reject unknown keys. Open objects follow OpenAPI default semantics,
          // and record/map schemas keep their declared value schema instead of
          // becoming strict objects. The generator normalizes a false
          // additionalProperties declaration to a `never` schema.
          const additional: unknown = ctx.schema.additionalProperties
          const closed =
            additional === false ||
            (typeof additional === "object" &&
              additional !== null &&
              "type" in additional &&
              additional.type === "never")
          if (closed) return base.attr("strict").call()
          return base
        },
        union(ctx: UnionResolverContext) {
          ctx.chain.current = ctx.nodes.base(ctx)
          const minimum = ctx.schema.minimum
          if (typeof minimum === "number") {
            return minimumRefine(ctx, minimum)
          }
          return ctx.chain.current
        },
        string(ctx: StringResolverContext) {
          const constNode = ctx.nodes.const(ctx)
          if (constNode) return constNode
          ctx.chain.current = ctx.nodes.base(ctx)
          const format = ctx.nodes.format(ctx)
          if (format) ctx.chain.current = format
          const min = ctx.schema.minLength
          const max = ctx.schema.maxLength
          if (typeof min === "number") {
            ctx.chain.current = codepointLengthRefine(ctx, ">=", min)
          }
          if (typeof max === "number") {
            ctx.chain.current = codepointLengthRefine(ctx, "<=", max)
          }
          const pattern = ctx.nodes.pattern(ctx)
          if (pattern) ctx.chain.current = pattern
          return ctx.chain.current
        },
      },
    },
  ],
}
