/**
 * Hardened Server-Sent Events client for the generated operator SDK.
 *
 * Upstream @hey-api/openapi-ts@0.99.0 turns every non-2xx response into a plain
 * Error, retries non-transient failures (including 401), and uses exponential
 * backoff without jitter. This client preserves the HTTP status, ErrorEnvelope
 * body, and response headers in `SseError`, retries only transient failures,
 * and adds bounded jitter to the retry delay.
 */

interface SseConfigLike {
  method?: string
  responseTransformer?: (data: unknown) => Promise<unknown>
  responseValidator?: (data: unknown) => Promise<unknown>
}

export type ServerSentEventsOptions<TData = unknown> = Omit<
  RequestInit,
  "method"
> &
  Pick<
    SseConfigLike,
    "method" | "responseTransformer" | "responseValidator"
  > & {
    fetch?: typeof fetch
    onRequest?: (url: string, init: RequestInit) => Promise<Request>
    onSseError?: (error: unknown) => void
    onSseEvent?: (event: StreamEvent<TData>) => void
    serializedBody?: RequestInit["body"]
    sseDefaultRetryDelay?: number
    sseMaxRetryAttempts?: number
    sseMaxRetryDelay?: number
    sseSleepFn?: (ms: number) => Promise<void>
    url: string
  }

export interface StreamEvent<TData = unknown> {
  data: TData
  event?: string
  id?: string
  retry?: number
}

type StreamPayload<TData> =
  TData extends Record<string, unknown> ? TData[keyof TData] : TData

export type ServerSentEventsResult<
  TData = unknown,
  TReturn = void,
  TNext = unknown,
> = {
  stream: AsyncGenerator<StreamPayload<TData>, TReturn, TNext>
}

interface SseErrorOptions {
  status: number
  statusText: string
  headers: Headers
  data: unknown
  retryable: boolean
}

function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message
  if (typeof error === "string") return error
  try {
    const serialized: unknown = JSON.stringify(error)
    return typeof serialized === "string" && serialized.length > 0
      ? serialized
      : "unknown error"
  } catch {
    return "unknown error"
  }
}

export class SseError extends Error {
  readonly status: number
  readonly statusText: string
  readonly headers: Headers
  readonly data: unknown
  readonly retryable: boolean

  constructor(message: string, options: SseErrorOptions) {
    super(message)
    this.name = "SseError"
    this.status = options.status
    this.statusText = options.statusText
    this.headers = options.headers
    this.data = options.data
    this.retryable = options.retryable
  }
}

class SseTransportError extends Error {
  readonly reason: unknown

  constructor(reason: unknown) {
    super(`SSE transport failed: ${errorMessage(reason)}`)
    this.name = "SseTransportError"
    this.reason = reason
  }
}

interface SseStreamState {
  lastEventId: string | undefined
  retryDelay: number
}

interface ParsedBlock {
  data: unknown
  dataPresent: boolean
  eventName: string | undefined
  isJson: boolean
}

interface ProcessedBlock {
  data: unknown
  dataPresent: boolean
}

const DEFAULT_RETRY_DELAY_MS = 3000
const DEFAULT_MAX_RETRY_DELAY_MS = 30000
const JITTER_FRACTION = 0.25
const DRAIN_STATUS = 503
const DRAIN_HEADER = "x-ibex-drain"

function defaultSleep(ms: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) return Promise.resolve()
  return new Promise((resolve) => {
    const finish = () => {
      clearTimeout(timer)
      signal.removeEventListener("abort", finish)
      resolve()
    }
    const timer = setTimeout(finish, ms)
    signal.addEventListener("abort", finish, { once: true })
  })
}

function raceSleepWithAbort(
  sleepPromise: Promise<void>,
  signal: AbortSignal,
): Promise<void> {
  if (signal.aborted) return Promise.resolve()
  return new Promise((resolve, reject) => {
    let settled = false
    const onAbort = () => {
      settled = true
      resolve()
    }
    signal.addEventListener("abort", onAbort, { once: true })
    const settle = (action: () => void) => {
      if (settled) return
      settled = true
      signal.removeEventListener("abort", onAbort)
      action()
    }
    sleepPromise.then(
      () => settle(resolve),
      (error: unknown) => settle(() => reject(error)),
    )
  })
}

async function waitForBackoff(
  sleep: ((ms: number) => Promise<void>) | undefined,
  ms: number,
  signal: AbortSignal,
): Promise<void> {
  if (signal.aborted) return
  if (!sleep) {
    await defaultSleep(ms, signal)
    return
  }
  await raceSleepWithAbort(sleep(ms), signal)
}

function randomFraction(): number {
  const source = globalThis.crypto
  if (typeof source?.getRandomValues !== "function") return 0
  const values = new Uint32Array(1)
  source.getRandomValues(values)
  return (values[0] ?? 0) / 2 ** 32
}

function backoffDelay(
  baseDelay: number,
  attempt: number,
  maxDelay: number = DEFAULT_MAX_RETRY_DELAY_MS,
): number {
  const capped = Math.min(baseDelay * 2 ** (attempt - 1), maxDelay)
  const jitter = capped * JITTER_FRACTION * randomFraction()
  return Math.round(capped + jitter)
}

function parseJsonOrText(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

async function readResponseData(response: Response): Promise<unknown> {
  const text = await response.text().catch(() => "")
  return text ? parseJsonOrText(text) : undefined
}

function isRetryableResponse(response: Response): boolean {
  if (
    response.status === DRAIN_STATUS &&
    response.headers.get(DRAIN_HEADER)?.trim() === "1"
  ) {
    return false
  }
  return (
    response.status === 408 || response.status === 429 || response.status >= 500
  )
}

async function responseError(response: Response): Promise<SseError> {
  const data = await readResponseData(response)
  return new SseError(`SSE failed: ${response.status} ${response.statusText}`, {
    status: response.status,
    statusText: response.statusText,
    headers: response.headers,
    data,
    retryable: isRetryableResponse(response),
  })
}

function missingBodyError(response: Response): SseError {
  return new SseError("No body in SSE response", {
    status: response.status,
    statusText: response.statusText,
    headers: response.headers,
    data: undefined,
    retryable: false,
  })
}

function payloadHandlerError(
  response: Response,
  data: unknown,
  error: unknown,
): SseError {
  return new SseError(
    `SSE event payload handling failed: ${errorMessage(error)}`,
    {
      status: response.status,
      statusText: response.statusText,
      headers: response.headers,
      data,
      retryable: false,
    },
  )
}

function applyRetryDelay(line: string, state: SseStreamState): void {
  const parsed = Number.parseInt(line.replace(/^retry:\s*/, ""), 10)
  if (!Number.isNaN(parsed)) {
    state.retryDelay = parsed
  }
}

function parseMetadataLine(
  line: string,
  state: SseStreamState,
  eventName: string | undefined,
): string | undefined {
  if (line.startsWith("event:")) return line.replace(/^event:\s*/, "")
  if (line.startsWith("id:")) {
    state.lastEventId = line.replace(/^id:\s*/, "")
  } else if (line.startsWith("retry:")) {
    applyRetryDelay(line, state)
  }
  return eventName
}

function buildParsedBlock(
  dataLines: string[],
  eventName: string | undefined,
): ParsedBlock {
  if (dataLines.length === 0) {
    return { data: undefined, dataPresent: false, eventName, isJson: false }
  }
  const rawData = dataLines.join("\n")
  try {
    return {
      data: JSON.parse(rawData),
      dataPresent: true,
      eventName,
      isJson: true,
    }
  } catch {
    return { data: rawData, dataPresent: true, eventName, isJson: false }
  }
}

function parseBlock(block: string, state: SseStreamState): ParsedBlock {
  const dataLines: string[] = []
  let eventName: string | undefined

  for (const line of block.split("\n")) {
    if (line.startsWith("data:")) {
      dataLines.push(line.replace(/^data:\s*/, ""))
      continue
    }
    eventName = parseMetadataLine(line, state, eventName)
  }

  return buildParsedBlock(dataLines, eventName)
}

async function handleJsonPayload<TData>(
  data: unknown,
  response: Response,
  options: ServerSentEventsOptions<TData>,
): Promise<unknown> {
  try {
    if (options.responseValidator) {
      await options.responseValidator(data)
    }
    if (options.responseTransformer) {
      return await options.responseTransformer(data)
    }
    return data
  } catch (error) {
    throw payloadHandlerError(response, data, error)
  }
}

async function processBlock<TData>(
  block: string,
  response: Response,
  state: SseStreamState,
  options: ServerSentEventsOptions<TData>,
): Promise<ProcessedBlock> {
  const parsed = parseBlock(block, state)
  if (!parsed.dataPresent) {
    return { data: undefined, dataPresent: false }
  }
  const data = parsed.isJson
    ? await handleJsonPayload(parsed.data, response, options)
    : parsed.data

  options.onSseEvent?.({
    data: data as TData,
    event: parsed.eventName,
    id: state.lastEventId,
    retry: state.retryDelay,
  })

  return { data, dataPresent: true }
}

async function* processBlocks<TData>(
  blocks: string[],
  response: Response,
  state: SseStreamState,
  options: ServerSentEventsOptions<TData>,
): AsyncGenerator<StreamPayload<TData>, void, unknown> {
  for (const block of blocks) {
    const processed = await processBlock(block, response, state, options)
    if (processed.dataPresent) {
      yield processed.data as StreamPayload<TData>
    }
  }
}

interface NormalizedChunk {
  text: string
  pendingCr: boolean
}

function normalizeChunk(
  buffer: string,
  chunk: string,
  pendingCr: boolean,
): NormalizedChunk {
  const combined = `${buffer}${pendingCr ? "\r" : ""}${chunk}`
  const holdsTrailingCr = combined.endsWith("\r")
  const withoutTrailingCr = holdsTrailingCr ? combined.slice(0, -1) : combined
  return {
    text: withoutTrailingCr.replace(/\r\n?/g, "\n"),
    pendingCr: holdsTrailingCr,
  }
}

async function readChunk(
  reader: ReadableStreamDefaultReader<string>,
): Promise<ReadableStreamReadResult<string>> {
  try {
    return await reader.read()
  } catch (error) {
    throw new SseTransportError(error)
  }
}

async function* readEventStream<TData>(
  reader: ReadableStreamDefaultReader<string>,
  response: Response,
  state: SseStreamState,
  options: ServerSentEventsOptions<TData>,
): AsyncGenerator<StreamPayload<TData>, void, unknown> {
  let buffer = ""
  let pendingCr = false

  while (true) {
    const { done, value } = await readChunk(reader)
    if (done) return
    const normalized = normalizeChunk(buffer, value, pendingCr)
    pendingCr = normalized.pendingCr
    const blocks = normalized.text.split("\n\n")
    buffer = blocks.pop() ?? ""
    yield* processBlocks(blocks, response, state, options)
  }
}

async function cancelReader(
  reader: ReadableStreamDefaultReader<string>,
): Promise<void> {
  try {
    await reader.cancel()
  } catch {
    // Cancellation is best-effort; the stream may already be closed or errored.
  }
}

function releaseReader(reader: ReadableStreamDefaultReader<string>): void {
  try {
    reader.releaseLock()
  } catch {
    // The reader may already be released after cancellation.
  }
}

async function* createAttemptStream<TData>(
  response: Response,
  signal: AbortSignal,
  state: SseStreamState,
  options: ServerSentEventsOptions<TData>,
): AsyncGenerator<StreamPayload<TData>, void, unknown> {
  if (!response.body) {
    throw missingBodyError(response)
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  const onAbort = () => {
    void cancelReader(reader)
  }
  signal.addEventListener("abort", onAbort, { once: true })
  if (signal.aborted) onAbort()

  try {
    yield* readEventStream(reader, response, state, options)
  } finally {
    signal.removeEventListener("abort", onAbort)
    await cancelReader(reader)
    releaseReader(reader)
  }
}

function buildRequestInit<TData>(
  options: ServerSentEventsOptions<TData>,
  state: SseStreamState,
  signal: AbortSignal,
): RequestInit {
  const headers = new Headers(options.headers)
  if (state.lastEventId !== undefined) {
    headers.set("Last-Event-ID", state.lastEventId)
  }
  return {
    redirect: "follow",
    ...options,
    body: options.serializedBody,
    headers,
    signal,
  }
}

async function requestResponse<TData>(
  options: ServerSentEventsOptions<TData>,
  state: SseStreamState,
  signal: AbortSignal,
): Promise<Response> {
  const requestInit = buildRequestInit(options, state, signal)
  let request = new Request(options.url, requestInit)
  if (options.onRequest) {
    request = await options.onRequest(options.url, requestInit)
  }
  const fetchFn = options.fetch ?? globalThis.fetch
  try {
    return await fetchFn(request)
  } catch (error) {
    throw new SseTransportError(error)
  }
}

async function* openStream<TData>(
  options: ServerSentEventsOptions<TData>,
  state: SseStreamState,
  signal: AbortSignal,
): AsyncGenerator<StreamPayload<TData>, void, unknown> {
  const response = await requestResponse(options, state, signal)
  if (!response.ok) {
    throw await responseError(response)
  }
  yield* createAttemptStream(response, signal, state, options)
}

type RetryAction = "stop" | "throw" | "retry"

function isRetryableFailure(error: unknown): boolean {
  if (error instanceof SseError) return error.retryable
  return error instanceof SseTransportError
}

function retryAction(
  error: unknown,
  attempt: number,
  maxRetryAttempts: number | undefined,
  signal: AbortSignal,
): RetryAction {
  if (signal.aborted) return "stop"
  if (!isRetryableFailure(error)) return "throw"
  if (maxRetryAttempts !== undefined && attempt >= maxRetryAttempts) {
    return "throw"
  }
  return "retry"
}

export function createSseClient<TData = unknown>(
  options: ServerSentEventsOptions<TData>,
): ServerSentEventsResult<TData> {
  const maxRetryAttempts = options.sseMaxRetryAttempts
  const maxRetryDelay = options.sseMaxRetryDelay ?? DEFAULT_MAX_RETRY_DELAY_MS
  const state: SseStreamState = {
    lastEventId: undefined,
    retryDelay: options.sseDefaultRetryDelay ?? DEFAULT_RETRY_DELAY_MS,
  }
  const signal = options.signal ?? new AbortController().signal

  const createStream = async function* (): AsyncGenerator<
    StreamPayload<TData>,
    void,
    unknown
  > {
    let attempt = 0

    while (!signal.aborted) {
      attempt += 1
      try {
        yield* openStream(options, state, signal)
        return
      } catch (error) {
        options.onSseError?.(error)
        const action = retryAction(error, attempt, maxRetryAttempts, signal)
        if (action === "stop") return
        if (action === "throw") throw error
        await waitForBackoff(
          options.sseSleepFn,
          backoffDelay(state.retryDelay, attempt, maxRetryDelay),
          signal,
        )
      }
    }
  }

  return { stream: createStream() }
}
