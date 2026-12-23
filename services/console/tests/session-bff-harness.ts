import { IncomingMessage, ServerResponse } from "node:http"
import { Socket } from "node:net"

import { createEvent, type H3Event } from "h3"
import { vi } from "vitest"

import { toHttpError } from "../server/utils/operator/http"

export const API_ORIGIN = "https://operator-api.internal:8010"
export const CONSOLE_ORIGIN = "https://console.example"

export type FakeEvent = {
  event: H3Event
  req: IncomingMessage
  res: ServerResponse
}

export function fakeEvent(
  init: {
    url?: string
    headers?: Record<string, string>
  } = {},
): FakeEvent {
  const req = new IncomingMessage(new Socket())
  req.url = init.url ?? "/"
  req.method = "GET"
  req.headers = { host: "console.example", ...init.headers }
  const res = new ServerResponse(req)
  return { event: createEvent(req, res), req, res }
}

export function headerValue(value: string | number | string[] | undefined): string {
  if (Array.isArray(value)) return value.join("\n")
  return value === undefined ? "" : String(value)
}

export function setCookieList(res: ServerResponse): string[] {
  const value = res.getHeader("set-cookie")
  if (Array.isArray(value)) return value.map(String)
  return value === undefined ? [] : [String(value)]
}

/** A POST event with a body stream, so the capped reader sees real bytes. */
export function eventWithBody(init: {
  body?: string | Buffer
  headers?: Record<string, string>
  url?: string
}): FakeEvent {
  const req = new IncomingMessage(new Socket())
  req.url = init.url ?? "/api/operator/session/login"
  req.method = "POST"
  req.headers = { host: "console.example", ...init.headers }
  const res = new ServerResponse(req)
  const event = createEvent(req, res)
  if (init.body !== undefined) {
    req.push(Buffer.isBuffer(init.body) ? init.body : Buffer.from(init.body))
  }
  req.push(null)
  return { event, req, res }
}

export function upstream(body: unknown, init: { status?: number; setCookie?: string[] } = {}): Response {
  const headers = new Headers({ "content-type": "application/json" })
  for (const cookie of init.setCookie ?? []) headers.append("set-cookie", cookie)
  return new Response(JSON.stringify(body), {
    status: init.status ?? 200,
    headers,
  })
}

/** Authoritative IBEX error envelope shape returned by the operator API. */
export function errorEnvelope(code: string, message: string) {
  return {
    error: {
      code,
      message,
      request_id: "req-console-test",
      timestamp: "2026-11-23T12:00:00.000Z",
    },
  }
}

export function stubFetch(handler: (target: URL, init: RequestInit) => Response | Promise<Response>) {
  const fetchMock = vi.fn(async (input: URL | string, init?: RequestInit) =>
    handler(input instanceof URL ? input : new URL(String(input)), init ?? {}),
  )
  vi.stubGlobal("fetch", fetchMock)
  return fetchMock
}

/** Map a `fetchOperatorJson` rejection the way a BFF route does. */
export async function mappedHttpError(run: () => Promise<unknown>): Promise<unknown> {
  try {
    await run()
  } catch (error) {
    try {
      toHttpError(error)
    } catch (mapped) {
      return mapped
    }
  }
  return undefined
}
