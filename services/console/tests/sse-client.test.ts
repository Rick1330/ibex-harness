import { afterEach, describe, expect, it, vi } from "vitest"

import {
  SseError,
  createSseClient,
} from "../shared/operator/generated/core/serverSentEvents.gen"

const STREAM_URL = "https://operator.test/v1/operator/events/stream"

function jsonResponse(
  body: unknown,
  status: number,
  statusText: string,
  headers: Record<string, string> = {},
): Response {
  return new Response(JSON.stringify(body), {
    status,
    statusText,
    headers: { "content-type": "application/json", ...headers },
  })
}

async function captureRejection(promise: Promise<unknown>): Promise<unknown> {
  try {
    await promise
  } catch (error) {
    return error
  }
  throw new Error("Expected promise to reject")
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe("hardened operator SSE client", () => {
  it("surfaces a 401 ErrorEnvelope immediately without retrying", async () => {
    const envelope = {
      error: { code: "INVALID_TOKEN", message: "Invalid token" },
    }
    const fetchMock = vi.fn<typeof fetch>(async () =>
      jsonResponse(envelope, 401, "Unauthorized"),
    )
    const sleep = vi.fn(async () => undefined)
    const onSseError = vi.fn()
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
      sseSleepFn: sleep,
      sseMaxRetryAttempts: 5,
      onSseError,
    })

    const error = await captureRejection(stream.next())

    expect(error).toBeInstanceOf(SseError)
    const sseError = error as SseError
    expect(sseError.name).toBe("SseError")
    expect(sseError.status).toBe(401)
    expect(sseError.retryable).toBe(false)
    expect(sseError.data).toEqual(envelope)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(sleep).not.toHaveBeenCalled()
    expect(onSseError).toHaveBeenCalledWith(sseError)
  })

  it("surfaces a draining 503 without retrying and preserves headers", async () => {
    const envelope = {
      error: { code: "SERVICE_DEGRADED", message: "api is draining" },
    }
    const fetchMock = vi.fn<typeof fetch>(async () =>
      jsonResponse(envelope, 503, "Service Unavailable", {
        "x-ibex-drain": "1",
      }),
    )
    const sleep = vi.fn(async () => undefined)
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
      sseSleepFn: sleep,
      sseMaxRetryAttempts: 5,
    })

    const error = await captureRejection(stream.next())

    expect(error).toBeInstanceOf(SseError)
    const sseError = error as SseError
    expect(sseError.status).toBe(503)
    expect(sseError.retryable).toBe(false)
    expect(sseError.headers.get("x-ibex-drain")).toBe("1")
    expect(sseError.data).toEqual(envelope)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(sleep).not.toHaveBeenCalled()
  })

  it("retries a transient 503 with jittered backoff and yields SSE data", async () => {
    const degraded = jsonResponse(
      {
        error: { code: "SERVICE_DEGRADED", message: "temporarily unavailable" },
      },
      503,
      "Service Unavailable",
    )
    const sseResponse = new Response('id: 7\ndata: {"n":1}\n\n', {
      status: 200,
      headers: { "content-type": "text/event-stream" },
    })
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(degraded)
      .mockResolvedValueOnce(sseResponse)
    const sleep = vi.fn(async () => undefined)
    const onSseError = vi.fn()
    const random = vi
      .spyOn(globalThis.crypto, "getRandomValues")
      .mockImplementation((values) => {
        if (values instanceof Uint32Array) values[0] = 0x80000000
        return values
      })

    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
      sseDefaultRetryDelay: 100,
      sseSleepFn: sleep,
      onSseError,
    })

    const first = await stream.next()

    expect(first.done).toBe(false)
    expect(first.value).toEqual({ n: 1 })
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(onSseError).toHaveBeenCalledTimes(1)
    expect(onSseError.mock.calls[0]?.[0]).toBeInstanceOf(SseError)
    expect(sleep).toHaveBeenCalledTimes(1)
    const delay = sleep.mock.calls[0]?.[0]
    expect(delay).toBeGreaterThanOrEqual(100)
    expect(delay).toBeLessThanOrEqual(125)
    expect(delay).toBe(113)
    expect(random).toHaveBeenCalledTimes(1)
  })

  it("grows backoff exponentially across transient failures", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () =>
      jsonResponse(
        { error: { code: "SERVICE_DEGRADED", message: "still starting" } },
        503,
        "Service Unavailable",
      ),
    )
    const sleep = vi.fn(async () => undefined)
    vi.spyOn(globalThis.crypto, "getRandomValues").mockImplementation(
      (values) => {
        if (values instanceof Uint32Array) values[0] = 0
        return values
      },
    )
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
      sseDefaultRetryDelay: 100,
      sseSleepFn: sleep,
      sseMaxRetryAttempts: 3,
    })

    const error = await captureRejection(stream.next())

    expect(error).toBeInstanceOf(SseError)
    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(sleep).toHaveBeenCalledTimes(2)
    expect(sleep.mock.calls[0]?.[0]).toBe(100)
    expect(sleep.mock.calls[1]?.[0]).toBe(200)
  })

  it("propagates request-construction failures without retrying", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch")
    const sleep = vi.fn(async () => undefined)
    const onSseError = vi.fn()
    const { stream } = createSseClient({
      url: "/relative-stream-url",
      sseSleepFn: sleep,
      sseMaxRetryAttempts: 5,
      onSseError,
    })

    const error = await captureRejection(stream.next())

    expect(error).toBeInstanceOf(TypeError)
    expect(fetchSpy).not.toHaveBeenCalled()
    expect(sleep).not.toHaveBeenCalled()
    expect(onSseError).toHaveBeenCalledWith(error)
  })

  it("propagates onSseEvent callback failures without retrying", async () => {
    const sseResponse = new Response('data: {"n":1}\n\n', {
      status: 200,
      headers: { "content-type": "text/event-stream" },
    })
    const fetchMock = vi.fn<typeof fetch>(async () => sseResponse)
    const sleep = vi.fn(async () => undefined)
    const onSseError = vi.fn()
    const callbackError = new Error("event handler failed")
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
      sseSleepFn: sleep,
      sseMaxRetryAttempts: 5,
      onSseEvent: () => {
        throw callbackError
      },
      onSseError,
    })

    const error = await captureRejection(stream.next())

    expect(error).toBe(callbackError)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(sleep).not.toHaveBeenCalled()
    expect(onSseError).toHaveBeenCalledWith(callbackError)
  })

  it("retries fetch transport failures and preserves the original reason", async () => {
    const networkError = new TypeError("socket reset")
    const fetchMock = vi.fn<typeof fetch>(async () => {
      throw networkError
    })
    const sleep = vi.fn(async () => undefined)
    const onSseError = vi.fn()
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
      sseSleepFn: sleep,
      sseMaxRetryAttempts: 2,
      onSseError,
    })

    const error = await captureRejection(stream.next())

    const transportError = error as Error & { reason?: unknown }
    expect(error).toBeInstanceOf(Error)
    expect(transportError.message).toContain("socket reset")
    expect(transportError.reason).toBe(networkError)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(sleep).toHaveBeenCalledTimes(1)
    expect(onSseError).toHaveBeenCalledTimes(2)
  })

  it("stops retry backoff promptly when aborted during a custom sleep", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () =>
      jsonResponse(
        { error: { code: "SERVICE_DEGRADED", message: "still unavailable" } },
        503,
        "Service Unavailable",
      ),
    )
    let resolveSleep: () => void = () => undefined
    let markSleepStarted: () => void = () => undefined
    const sleepStarted = new Promise<void>((resolve) => {
      markSleepStarted = resolve
    })
    const sleep = vi.fn(
      (_ms: number) =>
        new Promise<void>((resolve) => {
          resolveSleep = resolve
          markSleepStarted()
        }),
    )
    const controller = new AbortController()
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
      sseSleepFn: sleep,
      sseMaxRetryAttempts: 5,
      signal: controller.signal,
    })

    const pending = stream.next()
    await sleepStarted
    controller.abort()
    const result = await pending

    expect(result.done).toBe(true)
    expect(result.value).toBeUndefined()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(sleep).toHaveBeenCalledTimes(1)
    resolveSleep()
  })

  it("ignores comment-only heartbeat blocks without emitting events", async () => {
    const sseResponse = new Response(': heartbeat\n\ndata: {"n":1}\n\n', {
      status: 200,
      headers: { "content-type": "text/event-stream" },
    })
    const fetchMock = vi.fn<typeof fetch>(async () => sseResponse)
    const onSseEvent = vi.fn()
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
      onSseEvent,
    })

    const first = await stream.next()

    expect(first.done).toBe(false)
    expect(first.value).toEqual({ n: 1 })
    expect(onSseEvent).toHaveBeenCalledTimes(1)
    expect(onSseEvent.mock.calls[0]?.[0]).toMatchObject({ data: { n: 1 } })
    const second = await stream.next()
    expect(second.done).toBe(true)
  })

  it("cancels the response body and unlocks it when the consumer returns early", async () => {
    const encoder = new TextEncoder()
    const cancel = vi.fn()
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('data: {"n":1}\n\n'))
      },
      cancel,
    })
    const sseResponse = new Response(body, {
      status: 200,
      headers: { "content-type": "text/event-stream" },
    })
    const fetchMock = vi.fn<typeof fetch>(async () => sseResponse)
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
    })

    const first = await stream.next()
    expect(first.value).toEqual({ n: 1 })
    await stream.return(undefined)

    expect(cancel).toHaveBeenCalledTimes(1)
    expect(sseResponse.body?.locked).toBe(false)
  })

  it("parses multi-line CRLF events split across chunk boundaries", async () => {
    const encoder = new TextEncoder()
    const chunks = ['data: {"a":\r', "\ndata: 1}\r\n\r\n"]
    let index = 0
    const body = new ReadableStream<Uint8Array>({
      pull(controller) {
        const chunk = chunks[index]
        index += 1
        if (chunk === undefined) {
          controller.close()
          return
        }
        controller.enqueue(encoder.encode(chunk))
      },
    })
    const sseResponse = new Response(body, {
      status: 200,
      headers: { "content-type": "text/event-stream" },
    })
    const fetchMock = vi.fn<typeof fetch>(async () => sseResponse)
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
    })

    const first = await stream.next()

    expect(first.done).toBe(false)
    expect(first.value).toEqual({ a: 1 })
    const second = await stream.next()
    expect(second.done).toBe(true)
  })

  it("wraps payload validation failures as non-retryable SseError", async () => {
    const sseResponse = new Response('data: {"type":"unexpected"}\n\n', {
      status: 200,
      headers: { "content-type": "text/event-stream" },
    })
    const fetchMock = vi.fn<typeof fetch>(async () => sseResponse)
    const sleep = vi.fn(async () => undefined)
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
      sseSleepFn: sleep,
      responseValidator: async () => {
        throw new Error("invalid event payload")
      },
    })

    const error = await captureRejection(stream.next())

    expect(error).toBeInstanceOf(SseError)
    const sseError = error as SseError
    expect(sseError.retryable).toBe(false)
    expect(sseError.status).toBe(200)
    expect(sseError.data).toEqual({ type: "unexpected" })
    expect(sseError.message).toContain("invalid event payload")
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(sleep).not.toHaveBeenCalled()
  })

  it("throws the transient error when retry attempts are exhausted", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () =>
      jsonResponse(
        { error: { code: "SERVICE_DEGRADED", message: "still unavailable" } },
        503,
        "Service Unavailable",
      ),
    )
    const sleep = vi.fn(async () => undefined)
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
      sseDefaultRetryDelay: 100,
      sseSleepFn: sleep,
      sseMaxRetryAttempts: 2,
    })

    const error = await captureRejection(stream.next())

    expect(error).toBeInstanceOf(SseError)
    expect((error as SseError).status).toBe(503)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(sleep).toHaveBeenCalledTimes(1)
  })

  it("replays Last-Event-ID across a reconnect", async () => {
    let sentEvent = false
    const firstBody = new ReadableStream<Uint8Array>({
      pull(controller) {
        if (!sentEvent) {
          sentEvent = true
          controller.enqueue(
            new TextEncoder().encode('id: 42\ndata: {"n":1}\n\n'),
          )
          return
        }
        controller.error(new Error("connection dropped"))
      },
    })
    const firstResponse = new Response(firstBody, {
      status: 200,
      headers: { "content-type": "text/event-stream" },
    })
    const secondResponse = new Response('data: {"n":2}\n\n', {
      status: 200,
      headers: { "content-type": "text/event-stream" },
    })
    const requests: Request[] = []
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      const request = input instanceof Request ? input : new Request(input)
      requests.push(request)
      return requests.length === 1 ? firstResponse : secondResponse
    })
    const sleep = vi.fn(async () => undefined)
    const { stream } = createSseClient({
      url: STREAM_URL,
      fetch: fetchMock,
      sseSleepFn: sleep,
    })

    const first = await stream.next()
    const second = await stream.next()

    expect(first.value).toEqual({ n: 1 })
    expect(second.value).toEqual({ n: 2 })
    expect(requests).toHaveLength(2)
    expect(requests[1]?.headers.get("Last-Event-ID")).toBe("42")
    expect(sleep).toHaveBeenCalledTimes(1)
  })
})
