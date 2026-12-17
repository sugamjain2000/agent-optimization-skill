/**
 * Companion Kit Client (@gecx/companion-kit)
 * 
 * Headless client that folds the host's events into a verified, reactive
 * state store (`ingestEnvelope`), dispatches operator inquiries and resolves
 * confirmation gates. Operations go to the kit's HTTP routes, or to the host
 * itself through `send`.
 */

import {
  CompanionClientState,
  CompanionEnvelope,
  CompanionEnvelopeV1,
  ClientTransportConfig,
  ClientEventSource,
  ClientWebSocket,
  KitOperation,
  InquiryRequestIdentity,
  SummaryRequestIdentity,
  SuggestionFeedbackReason,
  ToolExecutionRecord,
  WorkflowOverrideAction,
} from './types.js';
import { createInitialState, companionStateReducer } from './reducer.js';
import { upsertToolExecution } from './canonical-reducer.js';

export type StateListener = (state: CompanionClientState) => void;

const OPERATION_RESPONSE_MAX_BYTES = 16 * 1024;
// The BFF's provider HTTP operation is bounded at 30 seconds. The browser owns
// one 40-second request fence so authority, dispatch, and response settlement
// share the same deadline with transport overhead.
const OPERATION_REQUEST_TIMEOUT_MS = 40_000;
const OPERATION_ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/;
const OPERATION_STATES = new Set(['submitted', 'waiting', 'completed', 'failed']);
type OperationResponseState = 'submitted' | 'waiting' | 'completed' | 'failed';
interface OperationResponse { operationId: string; state: OperationResponseState }

class OperationResponseReadError extends Error {}
class OperationRequestDeadlineError extends Error {}

class OperationRequestDeadline {
  readonly controller = new AbortController();
  readonly reached: Promise<void>;
  private timer!: ReturnType<typeof setTimeout>;
  private reach!: () => void;
  private _expired = false;

  constructor() {
    this.reached = new Promise(resolve => {
      this.reach = resolve;
      this.timer = setTimeout(() => {
        this._expired = true;
        this.controller.abort();
        resolve();
      }, OPERATION_REQUEST_TIMEOUT_MS);
    });
  }

  get expired(): boolean {
    return this._expired;
  }

  clear(): void {
    clearTimeout(this.timer);
  }

  cancel(): void {
    if (this._expired) return;
    this._expired = true;
    clearTimeout(this.timer);
    this.controller.abort();
    this.reach();
  }
}

async function readOperationResponseBody(
  response: Response,
  deadline: OperationRequestDeadline,
): Promise<string> {
  const contentLength = response.headers.get('Content-Length');
  if (contentLength !== null) {
    const parsed = Number(contentLength);
    if (Number.isFinite(parsed) && parsed > OPERATION_RESPONSE_MAX_BYTES) {
      void response.body?.cancel().catch(() => undefined);
      throw new OperationResponseReadError();
    }
  }
  if (response.body === null) return '';

  const reader = response.body.getReader();
  const read = (async () => {
    const decoder = new TextDecoder('utf-8', { fatal: true });
    let bytes = 0;
    let value = '';
    try {
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) return value + decoder.decode();
        bytes += chunk.value.byteLength;
        if (bytes > OPERATION_RESPONSE_MAX_BYTES) {
          await reader.cancel().catch(() => undefined);
          throw new OperationResponseReadError();
        }
        value += decoder.decode(chunk.value, { stream: true });
      }
    } finally {
      reader.releaseLock();
    }
  })().then(
    value => ({ kind: 'body' as const, value }),
    () => ({ kind: 'failed' as const }),
  );
  // Preserve a terminal handler after the timeout cancels the reader so no
  // transport detail can reject into console output later.
  void read.then(() => undefined);
  const result = await Promise.race([
    read,
    deadline.reached.then(() => ({ kind: 'timeout' as const })),
  ]);
  if (result.kind !== 'body') {
    void reader.cancel().catch(() => undefined);
    throw new OperationResponseReadError();
  }
  return result.value;
}

export class CompanionTransportError extends Error {
  public readonly operation: string;
  public readonly status: number | undefined;
  public readonly code: string | undefined;

  constructor(message: string, operation: string, status?: number, code?: string) {
    super(message);
    this.name = 'CompanionTransportError';
    this.operation = operation;
    this.status = status;
    this.code = code;
  }
}

export class HeadlessCompanionClient {
  private _state: CompanionClientState;
  private _config: ClientTransportConfig;
  private _listeners: Set<StateListener> = new Set();
  private _eventSource: ClientEventSource | null = null;
  private _eventSourceOpening: Promise<void> | null = null;
  private _webSocket: ClientWebSocket | null = null;
  private _reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private _reconnectAttempts = 0;
  private _maxReconnectAttempts = 5;
  private _stopped = true;
  private _streamGeneration = 0;
  private _operationGeneration = 0;
  private _gateSubmissions = new Map<string, number>();
  private _mockTimers = new Set<ReturnType<typeof setTimeout>>();
  private _activeOperationDeadlines = new Set<OperationRequestDeadline>();
  private _operationSettlementTimers = new Map<string, ReturnType<typeof setTimeout>>();

  constructor(config: ClientTransportConfig) {
    this._config = config;
    this._state = createInitialState(config.conversationId);
  }

  public get state(): CompanionClientState {
    return this._state;
  }

  public subscribe(listener: StateListener): () => void {
    this._listeners.add(listener);
    listener(this._state);
    return () => {
      this._listeners.delete(listener);
    };
  }

  private _notify(): void {
    if (this._config.onStateChange) {
      this._config.onStateChange(this._state);
    }
    for (const listener of this._listeners) {
      listener(this._state);
    }
  }

  private _resolveUrl(path: string): URL {
    if (this._config.baseUrl === undefined) {
      throw new CompanionTransportError('This client has no base URL and no host send', 'url-resolution');
    }
    const base = this._config.baseUrl.replace(/\/$/, '');
    const value = `${base}/${path.replace(/^\//, '')}`;
    const configuredOrigin =
      typeof this._config.origin === 'function'
        ? this._config.origin()
        : this._config.origin;
    const browserOrigin =
      typeof globalThis.location === 'object' ? globalThis.location.origin : undefined;
    const origin = configuredOrigin ?? browserOrigin;
    try {
      const url = origin ? new URL(value, origin) : new URL(value);
      for (const [key, value] of Object.entries(this._config.query ?? {})) {
        url.searchParams.set(key, String(value));
      }
      return url;
    } catch {
      throw new CompanionTransportError(
        'Transport URL could not be resolved; provide an origin for a relative base URL',
        'url-resolution',
      );
    }
  }

  private async _requestContext(): Promise<{
    controllerId?: string | undefined;
    controllerEpoch?: number | undefined;
  }> {
    const context = await this._config.requestContext?.();
    if (!context) return {};

    const hasId = context.controllerId !== undefined;
    const hasEpoch = context.controllerEpoch !== undefined;
    if (hasId !== hasEpoch) {
      throw new CompanionTransportError(
        'Controller ID and epoch must be supplied together',
        'request-context',
      );
    }
    if (!hasId) return {};
    if (!context.controllerId?.trim() || !Number.isInteger(context.controllerEpoch) || context.controllerEpoch! < 1) {
      throw new CompanionTransportError('Controller context is invalid', 'request-context');
    }
    return {
      controllerId: context.controllerId,
      controllerEpoch: context.controllerEpoch,
    };
  }

  private async _mutationHeaders(): Promise<Record<string, string>> {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
    };
    const context = await this._requestContext();
    if (context.controllerId && context.controllerEpoch !== undefined) {
      const names = this._config.controllerHeaders ?? {
        controllerId: 'X-Pilot-Controller-ID',
        controllerEpoch: 'X-Pilot-Controller-Epoch',
      };
      headers[names.controllerId] = context.controllerId;
      headers[names.controllerEpoch] = String(context.controllerEpoch);
    }
    if (this._config.authToken) {
      const token =
        typeof this._config.authToken === 'function'
          ? await this._config.authToken()
          : this._config.authToken;
      headers['Authorization'] = `Bearer ${token}`;
    }
    return headers;
  }

  private async _post(path: KitOperation, body: Record<string, unknown>): Promise<Response> {
    const generation = this._operationGeneration;
    const headers = await this._mutationHeaders();
    this._requireOperationGeneration(generation);
    return this._send(path, body, headers);
  }

  /** One operation: to the host's `send` when it answers operations itself, else to the kit's HTTP route. */
  private _send(
    path: KitOperation,
    body: Record<string, unknown>,
    headers: Record<string, string>,
    signal?: AbortSignal,
  ): Promise<Response> {
    if (this._config.send) return this._config.send(path, body, signal);
    const fetcher = this._config.fetch ?? globalThis.fetch.bind(globalThis);
    return fetcher(this._resolveUrl(path), {
      method: 'POST',
      headers,
      credentials: this._config.withCredentials ? 'include' : 'same-origin',
      body: JSON.stringify(body),
      ...(signal ? { signal } : {}),
    });
  }

  private async _runOperationRequest(
    path: 'inquiry' | 'summary',
    body: Record<string, unknown>,
    failureMessage: string,
  ): Promise<OperationResponse> {
    const deadline = new OperationRequestDeadline();
    const generation = this._operationGeneration;
    this._activeOperationDeadlines.add(deadline);
    const request = (async () => {
      const headers = await this._mutationHeaders();
      // An authority lookup may ignore cancellation. Never let a late result
      // dispatch a billable mutation after the browser deadline has elapsed.
      if (deadline.expired) throw new OperationRequestDeadlineError();
      const response = await this._send(path, body, headers, deadline.controller.signal);
      if (generation !== this._operationGeneration) {
        void response.body?.cancel().catch(() => undefined);
        throw new OperationRequestDeadlineError();
      }
      if (deadline.expired) {
        void response.body?.cancel().catch(() => undefined);
        throw new OperationRequestDeadlineError();
      }
      return this._requireOperationResponse(response, path, failureMessage, deadline);
    })();
    const terminal = request.then(
      value => ({ kind: 'complete' as const, value }),
      error => ({ kind: 'failed' as const, error }),
    );
    // Fetch implementations may ignore AbortSignal and settle after the caller
    // has received a bounded unknown-outcome failure. Keep that loser handled.
    void terminal.then(() => undefined);
    try {
      const result = await Promise.race([
        terminal,
        deadline.reached.then(() => ({ kind: 'timeout' as const })),
      ]);
      if (result.kind === 'complete') return result.value;
      if (
        result.kind === 'timeout'
        || result.error instanceof OperationRequestDeadlineError
        || deadline.expired
      ) {
        const label = path === 'inquiry' ? 'Inquiry' : 'Summary';
        throw new CompanionTransportError(
          `${label} request outcome is unknown after timeout`,
          path,
        );
      }
      if (result.error instanceof CompanionTransportError) throw result.error;
      const label = path === 'inquiry' ? 'Inquiry' : 'Summary';
      throw new CompanionTransportError(
        `${label} request failed before receiving an HTTP response`,
        path,
      );
    } finally {
      deadline.clear();
      this._activeOperationDeadlines.delete(deadline);
    }
  }

  private async _requireOk(
    response: Response, operation: string, message: string, rawBody?: string,
  ): Promise<void> {
    if (response.ok) return;
    let detailMessage = `${message} with HTTP ${response.status}`;
    let code: string | undefined;
    const deadline = new OperationRequestDeadline();
    try {
      const value = JSON.parse(rawBody ?? await readOperationResponseBody(response, deadline));
      const serverMessage = value?.error?.message ?? value?.detail?.message ?? value?.detail ?? value?.message;
      const serverCode = value?.error?.code ?? value?.detail?.code ?? value?.code;
      if (typeof serverMessage === 'string' && serverMessage.trim()) detailMessage = serverMessage.trim();
      if (typeof serverCode === 'string' && serverCode.trim()) code = serverCode.trim();
    } catch {
      // Preserve the HTTP failure when a bounded body cannot be decoded.
    } finally {
      deadline.clear();
    }
    throw new CompanionTransportError(detailMessage, operation, response.status, code);
  }

  private async _requireOperationResponse(
    response: Response,
    operation: 'inquiry' | 'summary',
    failureMessage: string,
    deadline: OperationRequestDeadline,
  ): Promise<OperationResponse> {
    let rawBody: string;
    try {
      rawBody = await readOperationResponseBody(response, deadline);
    } catch {
      if (deadline.expired) throw new OperationRequestDeadlineError();
      if (!response.ok) throw new CompanionTransportError(`${failureMessage} with HTTP ${response.status}`, operation, response.status);
      throw new CompanionTransportError(
        'Kit operation response could not be read',
        operation,
        response.status,
      );
    }
    await this._requireOk(response, operation, failureMessage, rawBody);

    let value: unknown;
    try {
      value = JSON.parse(rawBody) as unknown;
    } catch {
      throw new CompanionTransportError(
        'Kit operation response was invalid',
        operation,
        response.status,
      );
    }
    if (value === null || typeof value !== 'object') {
      throw new CompanionTransportError(
        'Kit operation response was invalid',
        operation,
        response.status,
      );
    }
    const operationId = 'operationId' in value ? value.operationId : undefined;
    const state = 'state' in value ? value.state : undefined;
    if (
      typeof operationId !== 'string'
      || !OPERATION_ID.test(operationId)
      || typeof state !== 'string'
      || !OPERATION_STATES.has(state)
    ) {
      throw new CompanionTransportError(
        'Kit operation response was invalid',
        operation,
        response.status,
      );
    }
    return { operationId, state: state as OperationResponseState };
  }

  private _terminalizeOperation(
    operationId: string,
    state: 'completed' | 'failed',
  ): void {
    const existing = Object.hasOwn(this._state.operations, operationId) ? this._state.operations[operationId] : undefined;
    if (existing?.state === 'completed' || existing?.state === 'failed') return;
    const now = new Date().toISOString();
    this._state = {
      ...this._state,
      operations: {
        ...this._state.operations,
        [operationId]: {
          operationId,
          state,
          question: existing?.question,
          errorMessage: existing?.errorMessage,
          startedAt: existing?.startedAt ?? now,
          updatedAt: now,
        },
      },
    };
  }

  private _refreshGenerating(): void {
    const hasPendingState = Object.values(this._state.operations).some(
      operation => operation.state === 'submitted' || operation.state === 'waiting',
    );
    const isGenerating =
      this._activeOperationDeadlines.size > 0 ||
      this._operationSettlementTimers.size > 0 ||
      hasPendingState;
    if (this._state.isGenerating !== isGenerating) {
      this._state = { ...this._state, isGenerating };
    }
    // One operation can settle while another keeps the spinner active.
    // Subscribers still need the changed per-operation state immediately.
    this._notify();
  }

  private _beginOperation(operationId: string, question?: string): void {
    const existing = Object.hasOwn(this._state.operations, operationId) ? this._state.operations[operationId] : undefined;
    const now = new Date().toISOString();
    this._state = {
      ...this._state,
      operations: {
        ...this._state.operations,
        [operationId]: {
          operationId,
          state: existing?.state === 'completed' || existing?.state === 'failed'
            ? existing.state
            : 'submitted',
          question: question ?? existing?.question,
          errorMessage: existing?.errorMessage,
          startedAt: existing?.startedAt ?? now,
          updatedAt: now,
        },
      },
      isGenerating: true,
    };
  }

  private _settleOperation(
    operationId?: string,
    terminalState: 'completed' | 'failed' = 'failed',
  ): void {
    if (operationId) {
      const timer = this._operationSettlementTimers.get(operationId);
      if (timer) clearTimeout(timer);
      this._operationSettlementTimers.delete(operationId);
      this._terminalizeOperation(operationId, terminalState);
    } else {
      for (const timer of this._operationSettlementTimers.values()) clearTimeout(timer);
      this._operationSettlementTimers.clear();
      const operations = { ...this._state.operations };
      const now = new Date().toISOString();
      for (const [id, operation] of Object.entries(operations)) {
        if (operation.state === 'submitted' || operation.state === 'waiting') {
          operations[id] = { ...operation, state: terminalState, updatedAt: now };
        }
      }
      this._state = { ...this._state, operations };
    }
    this._refreshGenerating();
  }

  private _trackAcceptedOperation(
    operation: OperationResponse,
    kind: 'inquiry' | 'summary',
    requestedOperationId: string,
  ): void {
    if (operation.operationId !== requestedOperationId) {
      this._settleOperation(
        requestedOperationId,
        operation.state === 'failed' ? 'failed' : 'completed',
      );
    }
    const streamed = Object.hasOwn(this._state.operations, operation.operationId) ? this._state.operations[operation.operationId] : undefined;
    if (streamed?.state === 'completed' || streamed?.state === 'failed') {
      this._settleOperation(operation.operationId, streamed.state);
      return;
    }
    if (operation.state === 'completed') {
      this._settleOperation(operation.operationId, 'completed');
      return;
    }
    if (operation.state === 'failed') {
      this._settleOperation(operation.operationId);
      throw new CompanionTransportError('Kit operation reported failure', kind);
    }
    const existingOperation = Object.hasOwn(this._state.operations, operation.operationId) ? this._state.operations[operation.operationId] : undefined;
    const now = new Date().toISOString();
    this._state = {
      ...this._state,
      operations: {
        ...this._state.operations,
        [operation.operationId]: {
          operationId: operation.operationId,
          state: operation.state,
          question: existingOperation?.question,
          errorMessage: existingOperation?.errorMessage,
          startedAt: existingOperation?.startedAt ?? now,
          updatedAt: now,
        },
      },
    };
    this._syncOperationSettlementTimers();
    this._refreshGenerating();
  }

  private _syncOperationSettlementTimers(): void {
    // Summary IDs are assigned by the server. An event can reveal one before
    // its HTTP response is lost, so every observed pending operation needs its own
    // deadline. Replays and late HTTP acceptance must not move that deadline.
    for (const [id, timer] of this._operationSettlementTimers) {
      const state = this._state.operations[id]?.state;
      if (state !== 'submitted' && state !== 'waiting') {
        clearTimeout(timer);
        this._operationSettlementTimers.delete(id);
      }
    }
    for (const operation of Object.values(this._state.operations)) {
      if (
        (operation.state === 'submitted' || operation.state === 'waiting')
        && !this._operationSettlementTimers.has(operation.operationId)
      ) {
        this._operationSettlementTimers.set(operation.operationId, setTimeout(() => {
          this._settleOperation(operation.operationId, 'failed');
        }, OPERATION_REQUEST_TIMEOUT_MS));
      }
    }
  }

  private _requireOperationGeneration(generation: number): void {
    if (generation !== this._operationGeneration) throw new OperationRequestDeadlineError();
  }

  private _scheduleMock(callback: () => void, delay: number): void {
    const timer = setTimeout(() => {
      this._mockTimers.delete(timer);
      callback();
    }, delay);
    this._mockTimers.add(timer);
  }

  private _transportFailure(error: unknown, operation: string, message: string): CompanionTransportError {
    if (error instanceof CompanionTransportError) return error;
    return new CompanionTransportError(message, operation);
  }

  private _mutationId(operation: 'inquiry' | 'summary'): string {
    const supplied = this._config.mutationIdFactory?.(operation);
    if (supplied) return supplied;
    const randomId = globalThis.crypto?.randomUUID?.() ??
      `${Date.now()}_${Math.random().toString(36).slice(2)}`;
    return `${operation}_${randomId}`;
  }

  private _setStreaming(isStreaming: boolean): void {
    if (this._state.isStreaming === isStreaming) return;
    this._state = { ...this._state, isStreaming };
    this._notify();
  }

  private _closeEventSource(): void {
    if (!this._eventSource) return;
    const source = this._eventSource;
    this._eventSource = null;
    source.close();
  }

  private _scheduleSseReconnect(): void {
    if (this._stopped || this._reconnectTimer || this._reconnectAttempts >= this._maxReconnectAttempts) {
      return;
    }
    const delay = Math.min(1000 * Math.pow(2, this._reconnectAttempts), 10000);
    this._reconnectAttempts++;
    this._reconnectTimer = setTimeout(() => {
      this._reconnectTimer = null;
      if (this._stopped) return;
      this._ensureSse().catch((error: unknown) => {
        const transportError = this._transportFailure(
          error,
          'stream',
          'SSE reconnect failed',
        );
        this._config.onError?.(transportError);
        this._scheduleSseReconnect();
      });
    }, delay);
  }

  private async _openSse(): Promise<void> {
    const generation = this._streamGeneration;
    const url = this._resolveUrl('stream');
    url.searchParams.set('conversationId', this._config.conversationId);
    if (this._state.lastSequence > 0) {
      url.searchParams.set('afterSequence', String(this._state.lastSequence));
    }
    const context = await this._requestContext();
    if (this._stopped || generation !== this._streamGeneration) return;
    if (context.controllerId && context.controllerEpoch !== undefined) {
      url.searchParams.set('controllerId', context.controllerId);
      url.searchParams.set('controllerEpoch', String(context.controllerEpoch));
    }

    const eventSourceFactory =
      this._config.eventSourceFactory ??
      ((streamUrl: string, options: EventSourceInit) => new EventSource(streamUrl, options));
    const source = eventSourceFactory(url.toString(), {
      withCredentials: this._config.withCredentials ?? true,
    });
    this._eventSource = source;

    source.onopen = () => {
      if (this._eventSource !== source || this._stopped) return;
      this._reconnectAttempts = 0;
      this._setStreaming(true);
    };

    source.onmessage = (event) => {
      if (this._eventSource !== source || this._stopped) return;
      try {
        const envelope: CompanionEnvelope = JSON.parse(event.data);
        this.ingestEnvelope(envelope);
      } catch (err) {
        console.error('[HeadlessCompanionClient] SSE message was not valid JSON');
        this._config.onError?.(
          new CompanionTransportError('SSE message was not valid JSON', 'stream-parse'),
        );
      }
    };

    source.onerror = () => {
      if (this._eventSource !== source || this._stopped) return;
      this._closeEventSource();
      this._setStreaming(false);
      this._config.onError?.(
        new CompanionTransportError('SSE stream encountered an error', 'stream'),
      );
      this._scheduleSseReconnect();
    };
  }

  private async _ensureSse(): Promise<void> {
    if (this._eventSource) return;
    if (this._eventSourceOpening) return this._eventSourceOpening;

    const opening = this._openSse();
    this._eventSourceOpening = opening;
    try {
      await opening;
    } finally {
      if (this._eventSourceOpening === opening) {
        this._eventSourceOpening = null;
      }
    }
  }

  /**
   * Connect to the streaming transport (SSE or WebSocket) with replay cursor support.
   */
  public async connect(): Promise<void> {
    const transport = this._config.transport ?? 'http';
    const wasStopped = this._stopped;
    this._stopped = false;
    if (wasStopped) {
      this._reconnectAttempts = 0;
      this._streamGeneration++;
    }

    if (transport === 'mock') {
      this._state = { ...this._state, isStreaming: true };
      this._notify();
      return;
    }

    if (transport === 'sse') {
      await this._ensureSse();
    } else if (transport === 'websocket') {
      const generation = this._streamGeneration;
      const wsUrl = this._resolveUrl('ws');
      if (wsUrl.protocol === 'http:') wsUrl.protocol = 'ws:';
      if (wsUrl.protocol === 'https:') wsUrl.protocol = 'wss:';
      if (wsUrl.protocol !== 'ws:' && wsUrl.protocol !== 'wss:') {
        throw new CompanionTransportError('WebSocket URL must use ws or wss', 'url-resolution');
      }
      wsUrl.searchParams.set('conversationId', this._config.conversationId);
      if (this._state.lastSequence > 0) {
        wsUrl.searchParams.set('afterSequence', String(this._state.lastSequence));
      }
      const context = await this._requestContext();
      if (this._stopped || generation !== this._streamGeneration) return;
      if (context.controllerId && context.controllerEpoch !== undefined) {
        wsUrl.searchParams.set('controllerId', context.controllerId);
        wsUrl.searchParams.set('controllerEpoch', String(context.controllerEpoch));
      }

      const webSocketFactory =
        this._config.webSocketFactory ??
        ((url: string) => new WebSocket(url));
      const socket: ClientWebSocket = webSocketFactory(wsUrl.toString());
      this._webSocket = socket;

      socket.onopen = () => {
        if (this._webSocket !== socket || this._stopped) return;
        this._reconnectAttempts = 0;
        this._setStreaming(true);
      };

      socket.onmessage = (event) => {
        if (this._webSocket !== socket || this._stopped) return;
        try {
          const envelope: CompanionEnvelope = JSON.parse(event.data);
          this.ingestEnvelope(envelope);
        } catch {
          console.error('[HeadlessCompanionClient] WebSocket message was not valid JSON');
          this._config.onError?.(
            new CompanionTransportError('WebSocket message was not valid JSON', 'stream-parse'),
          );
        }
      };

      socket.onerror = (err) => {
        if (this._webSocket !== socket || this._stopped) return;
        console.error('[HeadlessCompanionClient] WebSocket error:', err);
        if (this._config.onError) {
          this._config.onError(
            new CompanionTransportError('WebSocket encountered an error', 'stream'),
          );
        }
      };

      socket.onclose = () => {
        if (this._webSocket !== socket) return;
        this._webSocket = null;
        this._setStreaming(false);
      };
    }
  }

  /**
   * Stop: settle every open operation and ignore late responses.
   */
  public disconnect(): void {
    this._stopped = true;
    this._streamGeneration++;
    this._operationGeneration++;
    this._gateSubmissions.clear();
    for (const timer of this._mockTimers) clearTimeout(timer);
    this._mockTimers.clear();
    for (const deadline of this._activeOperationDeadlines) deadline.cancel();
    this._activeOperationDeadlines.clear();
    this._settleOperation();
    this._eventSourceOpening = null;
    if (this._reconnectTimer) {
      clearTimeout(this._reconnectTimer);
      this._reconnectTimer = null;
    }
    this._closeEventSource();
    if (this._webSocket) {
      this._webSocket.close();
      this._webSocket = null;
    }
    this._setStreaming(false);
  }

  /**
   * Ingest an incoming telemetry envelope into the state machine
   */
  public ingestEnvelope(envelope: CompanionEnvelope): void {
    if ('schemaVersion' in envelope && envelope.schemaVersion === 'companion_event_v1') {
      const v1 = envelope as CompanionEnvelopeV1;
      if (v1.conversationId !== this._config.conversationId) return;
      // G16: hosts fold chrome (transcript/lifecycle/media) from the
      // same stream the kit reduces; the raw tap sees every envelope.
      this._config.onEnvelope?.(v1);
      if (
        this._config.onHostEvent &&
        (v1.kind.startsWith('host.') ||
          v1.kind.startsWith('custom.') ||
          (v1.payload && 'type' in v1.payload && (v1.payload.type.startsWith('host_') || v1.payload.type.startsWith('custom_'))))
      ) {
        this._config.onHostEvent(v1);
      }
    }
    this._state = companionStateReducer(this._state, envelope);
    // Reconcile accepted state, never an envelope rejected by replay guards.
    this._syncOperationSettlementTimers();
    const hasPendingOperation = Object.values(this._state.operations).some(
      operation => operation.state === 'submitted' || operation.state === 'waiting',
    );
    this._state = {
      ...this._state,
      isGenerating: hasPendingOperation || this._activeOperationDeadlines.size > 0 || this._operationSettlementTimers.size > 0,
    };
    this._notify();
  }

  /**
   * Request manual or on-demand summary generation for the current conversation.
   */
  public async generateSummary(
    sections?: string[],
    identity: SummaryRequestIdentity = {},
  ): Promise<void> {
    const idempotencyKey = identity.idempotencyKey ?? this._mutationId('summary');
    const operationId = identity.operationId ?? idempotencyKey;
    const generation = this._operationGeneration;
    this._beginOperation(operationId);
    this._notify();

    if (this._config.transport === 'mock') {
      this._scheduleMock(() => {
        const mockSummaryEnvelope: CompanionEnvelope = {
          schemaVersion: 'companion_event_v1',
          eventId: `evt_sum_${Date.now()}`,
          conversationId: this._config.conversationId,
          sequence: this._state.lastSequence + 1,
          occurredAt: new Date().toISOString(),
          kind: 'companion.surface.upsert',
          payload: {
            type: 'summary',
            summaryId: `sum_${Date.now()}`,
            sections: {
              issue: 'Caller requested verification of Prior Authorization status for prescription renewal.',
              resolution: 'Advocate confirmed Prior Auth is approved under Reference AUTH-99120 and active through end of calendar year.',
              followUp: 'No further action required; pharmacy notified electronically.',
            },
          },
        };
        this.ingestEnvelope(mockSummaryEnvelope);
        this._settleOperation(operationId, 'completed');
      }, 300);
      return;
    }

    try {
      const operation = await this._runOperationRequest(
        'summary',
        {
          conversation: this._config.conversationId,
          sections,
          idempotencyKey,
          lastSequence: this._state.lastSequence,
        },
        'Summary generation request failed',
      );
      this._requireOperationGeneration(generation);
      this._trackAcceptedOperation(operation, 'summary', operationId);
    } catch (err) {
      if (generation !== this._operationGeneration) {
        throw new CompanionTransportError('Operation canceled by disconnect or reset', 'summary');
      }
      if (this._state.operations[operationId]?.state === 'completed') {
        this._refreshGenerating();
        return;
      }
      const failure = this._transportFailure(
        err,
        'summary',
        'Summary request failed before receiving an HTTP response',
      );
      console.error('[HeadlessCompanionClient] Failed to generate summary:', failure);
      this._settleOperation(operationId, 'failed');
      throw failure;
    }
  }

  /**
   * Mark a proactive suggestion or smart reply as accepted/used by the advocate.
   */
  public async markSuggestionUsed(suggestionId: string, text?: string): Promise<void> {
    await this.submitFeedback(suggestionId, 'CLICKED_AND_COPIED', undefined, text);
  }

  /**
   * Submit an on-demand reactive inquiry from the human operator.
   * Automatically prefixes the text with 'HUMAN_AGENT_INQUIRY:' per GECX runtime protocol.
   */
  public async ask(
    inquiryText: string,
    identity: InquiryRequestIdentity = {},
  ): Promise<void> {
    // The client owns the inquiryId (G15-R1a): the optimistic message
    // uses it and the BFF echoes it on the stream's operator_inquiry
    // event, so the reducer reconciles the two by exact id — no
    // content or timestamp heuristics.
    const inquiryId = identity.inquiryId ?? identity.idempotencyKey ?? this._mutationId('inquiry');
    const operationId = identity.operationId ?? inquiryId;
    const generation = this._operationGeneration;
    const alreadyOptimistic = this._state.reactiveThread.some(({ id }) => id === inquiryId);
    const newThread = alreadyOptimistic
      ? this._state.reactiveThread
      : [
          ...this._state.reactiveThread,
          {
            id: inquiryId,
            role: 'user' as const,
            content: inquiryText,
            timestamp: new Date().toISOString(),
            operationId,
          },
        ];

    if (!alreadyOptimistic || !this._state.isGenerating) {
      this._state = {
        ...this._state,
        reactiveThread: newThread,
        isGenerating: true,
      };
      this._beginOperation(operationId, inquiryText);
      this._notify();
    }

    const formattedQuery = `HUMAN_AGENT_INQUIRY: ${inquiryText.trim()}`;

    if (this._config.transport === 'mock') {
      this._scheduleMock(() => {
        const mockEnvelope: CompanionEnvelope = {
          conversation: this._config.conversationId,
          turnIndex: this._state.lastCommittedTurnIndex + 1,
          timestamp: new Date().toISOString(),
          generateCompanionSuggestionsResponse: {
            reactiveResponse: {
              inquiryId: `resp_${Date.now()}`,
              response: `Here is what I found about "${inquiryText}"`,
            },
          },
        };
        this.ingestEnvelope(mockEnvelope);
        this._settleOperation(operationId, 'completed');
      }, 300);
      return;
    }

    try {
      const operation = await this._runOperationRequest('inquiry', {
        conversation: this._config.conversationId,
        query: formattedQuery,
        inquiryId,
        idempotencyKey: identity.idempotencyKey ?? inquiryId,
        lastSequence: this._state.lastSequence,
        operationId,
      }, 'Inquiry request failed');
      this._requireOperationGeneration(generation);
      this._trackAcceptedOperation(operation, 'inquiry', operationId);
    } catch (err) {
      if (generation !== this._operationGeneration) {
        throw new CompanionTransportError('Operation canceled by disconnect or reset', 'inquiry');
      }
      const streamedOperationId = this._state.reactiveThread.find(
        message => message.role === 'user' && message.id === inquiryId,
      )?.operationId;
      const failedOperationId = identity.operationId ?? streamedOperationId ?? operationId;
      if (this._state.operations[failedOperationId]?.state === 'completed') {
        this._refreshGenerating();
        return;
      }
      const failure = this._transportFailure(
        err,
        'inquiry',
        'Inquiry request failed before receiving an HTTP response',
      );
      console.error('[HeadlessCompanionClient] Failed to submit operator inquiry:', failure);
      this._settleOperation(failedOperationId, 'failed');
      throw failure;
    }
  }

  /**
   * Resolve a pending Human-in-the-Loop confirmation gate for a server-side tool
   * with optimistic status update and rollback on network failure.
   */
  public async confirmGate(
    gateId: string,
    approved: boolean,
    overrides?: Record<string, unknown>
  ): Promise<void> {
    const gate = Object.hasOwn(this._state.pendingGates, gateId) ? this._state.pendingGates[gateId] : undefined;
    if (!gate) {
      throw new Error(`[HeadlessCompanionClient] Gate with id ${gateId} not found in pending state`);
    }

    if (gate.status !== 'PENDING' || this._gateSubmissions.has(gateId)) {
      throw new Error('This approval is already being submitted or has been decided.');
    }

    const generation = this._operationGeneration;
    this._gateSubmissions.set(gateId, generation);
    // Optimistically update gate status
    this._state = {
      ...this._state,
      pendingGates: {
        ...this._state.pendingGates,
        [gateId]: {
          ...gate,
          status: approved ? 'CONFIRMED' : 'REJECTED',
        },
      },
    };
    this._notify();

    if (this._config.transport === 'mock') {
      this._scheduleMock(() => {
        const mockEnvelope: CompanionEnvelope = {
          conversation: this._config.conversationId,
          turnIndex: this._state.lastCommittedTurnIndex + 1,
          timestamp: new Date().toISOString(),
          generateCompanionSuggestionsResponse: {
            toolCallInfo: [
              {
                toolCall: {
                  id: gate.executionId || gateId,
                  executionId: gate.executionId || gateId,
                  displayName: gate.actionDescription,
                  tool: 'server_tool',
                  action: 'execute',
                  state: approved ? 'COMPLETED' : 'CANCELLED',
                },
                toolCallResult: approved
                  ? {
                      tool: 'server_tool',
                      action: 'execute',
                      content: { result: 'success', confirmationPassed: true },
                    }
                  : undefined,
              },
            ],
          },
        };
        this._gateSubmissions.delete(gateId);
        this.ingestEnvelope(mockEnvelope);
      }, 200);
      return;
    }

    try {
      const response = await this._post('gate', {
        conversation: this._config.conversationId,
        toolCallId: gateId,
        action: approved ? 'CONFIRM' : 'REJECT',
        overrides,
      });

      this._requireOperationGeneration(generation);
      await await this._requireOk(response, 'gate', 'Gate confirmation failed');
    } catch (err) {
      const failure = this._transportFailure(
        err,
        'gate',
        'Gate confirmation failed before receiving an HTTP response',
      );
      console.error(`[HeadlessCompanionClient] Failed to resolve confirmation gate ${gateId}:`, failure);
      if (generation !== this._operationGeneration) throw failure;
      const current = this._state.pendingGates[gateId];
      if (current?.executionId !== gate.executionId) throw failure;
      const terminal = this._state.toolExecutions.some((execution) =>
        execution.executionId === gate.executionId &&
        ['COMPLETED', 'FAILED', 'CANCELLED'].includes(execution.state),
      );
      const isOutcomeUnknown = failure.status === undefined || failure.code === 'COMPANION_REQUEST_OUTCOME_UNKNOWN';
      // Restore only this request's still-optimistic gate if outcome is unknown.
      // Definite failure removes the gate, leaving it terminal without retry.
      // Stream truth or another decision wins; never replace the whole concurrent gate map.
      if (terminal || !isOutcomeUnknown) {
        const pendingGates = { ...this._state.pendingGates };
        delete pendingGates[gateId];
        this._state = { ...this._state, pendingGates };
        this._notify();
      } else if (current?.status === (approved ? 'CONFIRMED' : 'REJECTED')) {
        this._state = {
          ...this._state,
          pendingGates: { ...this._state.pendingGates, [gateId]: { ...current, status: 'PENDING' } },
        };
        this._notify();
      }
      throw failure;
    } finally {
      if (this._gateSubmissions.get(gateId) === generation) this._gateSubmissions.delete(gateId);
    }
  }

  /**
   * Submit client-side tool execution results back to the companion runtime.
   */
  public async respondToTool(
    toolCallId: string,
    result: Record<string, unknown> | string
  ): Promise<void> {
    const generation = this._operationGeneration;
    const priorExecution = this._state.toolExecutions.find(execution => execution.executionId === toolCallId);
    try {
      if (this._config.transport !== 'mock') {
        const response = await this._post('tool-response', {
          conversation: this._config.conversationId,
          toolCallId,
          result,
        });
        this._requireOperationGeneration(generation);
        await this._requireOk(response, 'tool-response', 'Tool response submission failed');
      }

      this._requireOperationGeneration(generation);
      const currentExecution = this._state.toolExecutions.find(execution => execution.executionId === toolCallId);
      // A provider update is authoritative over this request's acknowledgment.
      if (currentExecution && (currentExecution !== priorExecution ||
        ['COMPLETED', 'FAILED', 'CANCELLED'].includes(currentExecution.state))) return;
      const executedInfo: ToolExecutionRecord = {
        executionId: toolCallId,
        displayName: 'client_side_tool:execute',
        tool: 'client_side_tool',
        action: 'execute',
        ...priorExecution,
        state: 'COMPLETED',
        executedAt: new Date().toISOString(),
      };
      const toolExecutions = upsertToolExecution(this._state.toolExecutions, executedInfo);
      this._state = {
        ...this._state,
        toolExecutions,
        executedTools: toolExecutions,
      };
      this._notify();
    } catch (err) {
      if (generation !== this._operationGeneration) {
        throw new CompanionTransportError('Operation canceled by disconnect or reset', 'tool-response');
      }
      const failure = this._transportFailure(
        err,
        'tool-response',
        'Tool response failed before receiving an HTTP response',
      );
      console.error(`[HeadlessCompanionClient] Failed to submit tool response for ${toolCallId}:`, failure);
      throw failure;
    }
  }

  /**
   * Update or merge blackboard variables (shared context between agent, CRM, and tools).
   */
  public updateBlackboard(variables: Record<string, unknown>): void {
    this._state = {
      ...this._state,
      blackboard: {
        ...this._state.blackboard,
        ...variables,
      },
    };
    this._notify();
  }

  /**
   * Optional helper: Submit advocate feedback on proactive guidance or suggested replies.
   */
  public async submitFeedback(
    suggestionId: string,
    rating: 'HELPFUL' | 'UNHELPFUL' | 'CLICKED_AND_COPIED' | 'DISMISSED',
    reasonCode?: SuggestionFeedbackReason,
    editedText?: string
  ): Promise<void> {
    if (this._config.transport === 'mock') {
      console.log(`[HeadlessCompanionClient] [Mock] Feedback submitted for ${suggestionId}: ${rating}`);
      return;
    }

    try {
      const response = await this._post('feedback', {
        conversation: this._config.conversationId,
        suggestionId,
        turnIndex: this._state.lastCommittedTurnIndex >= 0 ? this._state.lastCommittedTurnIndex : undefined,
        sequence: this._state.lastSequence,
        rating,
        reasonCode,
        editedText,
      });

      await this._requireOk(response, 'feedback', 'Feedback submission failed');
    } catch (err) {
      const failure = this._transportFailure(
        err,
        'feedback',
        'Feedback request failed before receiving an HTTP response',
      );
      console.error(`[HeadlessCompanionClient] Failed to submit feedback for ${suggestionId}:`, failure);
      throw failure;
    }
  }

  /**
   * Set or sync CRM / external caller context variables into the runtime.
   */
  public setContext(variables: Record<string, unknown>): void {
    this.updateBlackboard(variables);
  }

  /**
   * Dispatch a human agent workflow override action (start, complete, revert, edit variables, exit).
   */
  public async submitWorkflowAction(actionPayload: WorkflowOverrideAction): Promise<void> {
    if (this._config.transport === 'mock') {
      const wf = this._state.workflow;
      if (actionPayload.action === 'start_workflow') {
        const nextExecutionId = wf?.workflowId === actionPayload.workflowId ? (wf.executionId ?? 1) + 1 : 1;
        this._state = {
          ...this._state,
          workflow: {
            workflowId: actionPayload.workflowId,
            workflowDisplayName: wf?.workflowDisplayName ?? actionPayload.workflowId,
            executionId: nextExecutionId,
            executionState: 'RUNNING',
            activeStepId: wf?.steps[0]?.stepId ?? 'step_1',
            steps: (wf?.steps ?? []).map((s, idx) => ({
              ...s,
              state: idx === 0 ? 'ACTIVE' : 'NOT_STARTED',
              collectedVariables: {},
            })),
          },
        };
        this._notify();
        return;
      }

      if (!wf || wf.workflowId !== actionPayload.workflowId) {
        return;
      }

      if (actionPayload.action === 'edit_variables' && actionPayload.stepId) {
        const steps = wf.steps.map((s) =>
          s.stepId === actionPayload.stepId
            ? {
                ...s,
                collectedVariables: {
                  ...(s.collectedVariables ?? {}),
                  ...(actionPayload.variables ?? {}),
                },
              }
            : s
        );
        this._state = {
          ...this._state,
          workflow: { ...wf, steps },
          blackboard: { ...this._state.blackboard, ...(actionPayload.variables ?? {}) },
        };
        this._notify();
        return;
      }

      if (actionPayload.action === 'complete_step' && actionPayload.stepId) {
        const idx = wf.steps.findIndex((s) => s.stepId === actionPayload.stepId);
        const nextIdx = idx >= 0 && idx + 1 < wf.steps.length ? idx + 1 : -1;
        const steps = wf.steps.map((s, i) => {
          if (i === idx) {
            return {
              ...s,
              state: 'DONE' as const,
              collectedVariables: {
                ...(s.collectedVariables ?? {}),
                ...(actionPayload.variables ?? {}),
              },
            };
          }
          if (i === nextIdx) {
            return { ...s, state: 'ACTIVE' as const };
          }
          return s;
        });
        this._state = {
          ...this._state,
          workflow: {
            ...wf,
            executionState: nextIdx === -1 ? 'COMPLETED' : 'RUNNING',
            activeStepId: nextIdx >= 0 ? wf.steps[nextIdx]!.stepId : wf.activeStepId,
            steps,
          },
        };
        this._notify();
        return;
      }

      if (actionPayload.action === 'revert_step' && actionPayload.stepId) {
        const targetIdx = wf.steps.findIndex((s) => s.stepId === actionPayload.stepId);
        if (targetIdx >= 0) {
          const steps = wf.steps.map((s, i) => {
            if (i < targetIdx) return s;
            if (i === targetIdx) return { ...s, state: 'ACTIVE' as const };
            return { ...s, state: 'NOT_STARTED' as const };
          });
          this._state = {
            ...this._state,
            workflow: {
              ...wf,
              executionState: 'RUNNING',
              activeStepId: actionPayload.stepId,
              steps,
            },
          };
          this._notify();
        }
        return;
      }

      if (actionPayload.action === 'exit_workflow') {
        this._state = {
          ...this._state,
          workflow: {
            ...wf,
            executionState: 'MANUALLY_EXITED',
          },
        };
        this._notify();
        return;
      }
      return;
    }

    try {
      const body: Record<string, unknown> = {
        conversation: this._config.conversationId,
        action: actionPayload.action,
        workflowId: actionPayload.workflowId,
      };
      if (actionPayload.stepId !== undefined) {
        body.stepId = actionPayload.stepId;
      }
      if (actionPayload.variables !== undefined) {
        body.variables = actionPayload.variables;
      }

      const response = await this._post('workflow', body);
      await this._requireOk(response, 'workflow', 'Workflow action submission failed');
    } catch (err) {
      const failure = this._transportFailure(
        err,
        'workflow',
        'Workflow action request failed before receiving an HTTP response',
      );
      console.error(`[HeadlessCompanionClient] Failed to submit workflow action ${actionPayload.action}:`, failure);
      throw failure;
    }
  }

  public async startWorkflow(workflowId: string): Promise<void> {
    await this.submitWorkflowAction({ action: 'start_workflow', workflowId });
  }

  public async completeStep(
    workflowId: string,
    stepId: string,
    variables?: Record<string, string>
  ): Promise<void> {
    await this.submitWorkflowAction({ action: 'complete_step', workflowId, stepId, variables });
  }

  public async revertStep(workflowId: string, stepId: string): Promise<void> {
    await this.submitWorkflowAction({ action: 'revert_step', workflowId, stepId });
  }

  public async editStepVariables(
    workflowId: string,
    stepId: string,
    variables: Record<string, string>
  ): Promise<void> {
    await this.submitWorkflowAction({ action: 'edit_variables', workflowId, stepId, variables });
  }

  public async exitWorkflow(workflowId: string): Promise<void> {
    await this.submitWorkflowAction({ action: 'exit_workflow', workflowId });
  }

  public async submitStepInput(
    stepId: string,
    variables: Record<string, string>,
    workflowId?: string
  ): Promise<void> {
    const resolvedWfId = workflowId ?? this._state.workflow?.workflowId;
    if (!resolvedWfId) return;
    await this.editStepVariables(resolvedWfId, stepId, variables);
  }

  public async confirmStepAction(stepId: string, workflowId?: string): Promise<void> {
    const resolvedWfId = workflowId ?? this._state.workflow?.workflowId;
    if (!resolvedWfId) return;
    await this.completeStep(resolvedWfId, stepId);
  }

  /**
   * Reset client state
   */
  public reset(): void {
    this.disconnect();
    this._state = createInitialState(this._config.conversationId);
    this._notify();
  }
}
