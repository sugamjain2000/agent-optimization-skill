// Local stand-ins for backend/uim_connector: a Socket.IO notifier speaking the
// Google ui-connector protocol (rooms with /locations/<l> stripped, events named
// by data_type carrying the raw envelope) and a Dialogflow REST proxy with the
// same allow-list. Every proxied request is recorded to results/proxy-log.json;
// anything outside the allow-list answers 403 so a forbidden call is visible in
// the log, not silent.
import { mkdirSync, writeFileSync } from 'node:fs';
import { Server } from 'socket.io';

const PARENT = 'projects/cymbal-harness/locations/us-central1';
export const CONVERSATION = `${PARENT}/conversations/harness-call`;
export const STANDBY = `${PARENT}/conversations/standby`;
export const PROFILE = `${PARENT}/conversationProfiles/harness-profile`;
const CONV_ID = /conversations\/(harness-call(?:-b)?|standby)/;
const conv = (tail) => `${PARENT}/conversations/${tail.match(CONV_ID)[1]}`;
const room = (name) => String(name).replace(/\/locations\/[^/]+/, '');
const profile = () => ({name: PROFILE, displayName: 'Harness profile',
  humanAgentAssistantConfig: {humanAgentSuggestionConfig: {featureConfigs: [
    {suggestionFeature: {type: 'CONVERSATION_SUMMARIZATION'}},
  ]}}});

const proxyLog = [];
function record(method, path, status, body) {
  proxyLog.push(body === undefined ? { method, path, status } : { method, path, status, body });
  mkdirSync(new URL('../results', import.meta.url).pathname, { recursive: true });
  writeFileSync(new URL('../results/proxy-log.json', import.meta.url).pathname, JSON.stringify(proxyLog, null, 2));
}

const CALL = 'harness-call(?:-b)?|standby';
const READ_TAIL = new RegExp(`^conversations/${CALL}(/participants(/[A-Za-z0-9_-]+)?|/messages)?$|^conversationProfiles/harness-profile$`);
const WRITE_TAIL = new RegExp(`^conversations/${CALL}/participants/[A-Za-z0-9_-]+:analyzeContent$|^conversations/${CALL}/suggestions:[a-zA-Z]+$|^conversations/${CALL}:complete$|^answerRecords/[A-Za-z0-9_-]+$`);
const PATCH_TAIL = new RegExp(`^conversations/${CALL}/participants/[A-Za-z0-9_-]+$|^answerRecords/[A-Za-z0-9_-]+$`);

function reply(tail, method, requestBody) {
  if (method === 'GET') {
    if (tail === `conversationProfiles/harness-profile`)
      return profile();
    if (tail === `conversations/${tail.match(CONV_ID)?.[1]}`)
      return { name: conv(tail), lifecycleState: 'IN_PROGRESS', conversationProfile: PROFILE,
        initialConversationProfile: profile(),
        startTime: '2026-09-15T12:00:00Z', telephonyConnectionSettings: {} };
    if (tail === `conversations/${tail.match(CONV_ID)?.[1]}/participants`)
      return { participants: [
        { name: `${conv(tail)}/participants/agent`, role: 'HUMAN_AGENT' },
        { name: `${conv(tail)}/participants/customer`, role: 'END_USER' }] };
    if (tail === `conversations/${tail.match(CONV_ID)?.[1]}/participants/agent`)
      return { name: `${conv(tail)}/participants/agent`, role: 'HUMAN_AGENT' };
    if (tail === `conversations/${tail.match(CONV_ID)?.[1]}/participants/customer`)
      return { name: `${conv(tail)}/participants/customer`, role: 'END_USER' };
    if (tail === `conversations/${tail.match(CONV_ID)?.[1]}/messages`)
      return { messages: [] };
  }
  if (method === 'POST' && tail.endsWith(':analyzeContent')) {
    // A composer question answers synchronously with a reactiveResponse —
    // mirrors CES, which returns private answers in the analyzeContent body.
    const parsed = requestBody ? JSON.parse(requestBody) : {};
    if (parsed?.textInput?.companionQuery) {
      const convName = conv(tail);
      return { humanAgentSuggestionResults: [{
        generateCompanionSuggestionsResponse: {
          answerRecord: `${convName}/answerRecords/reactive-1`,
          companionSuggestion: {
            guidances: [],
            reactiveResponse: {
              response: 'A restricted status can carry a verification flag — it does not by itself confirm fraud.',
              groundingMetadata: {
                groundingChunks: [
                  { retrievedContext: { title: 'Card status and restrictions', uri: 'https://sop.example/card-status' } },
                ],
              },
            },
          },
        },
      }] };
    }
    return { humanAgentSuggestionResults: [] };
  }
  if (method === 'POST' && tail.endsWith('/suggestions:suggestConversationSummary'))
    return {summary: {answerRecord: `${PARENT}/answerRecords/harness-summary`, sortedTextSections: [
      {section: 'Situation', summary: 'The replacement card request was reviewed.'},
      {section: 'Resolution', summary: 'The member confirmed the delivery address.'},
    ]}};
  if (method === 'POST' && WRITE_TAIL.test(tail)) return {};
  if (method === 'PATCH' && tail.startsWith('conversations/standby/participants/'))
    return { name: `${conv(tail)}/participants/${tail.split('/').pop()}`,
      role: tail.endsWith('/agent') ? 'HUMAN_AGENT' : 'END_USER' };
  if (method === 'PATCH' && PATCH_TAIL.test(tail)) return {};
  return null;
}

const send = (res, status, body) => {
  res.statusCode = status;
  res.setHeader('Content-Type', 'application/json');
  res.end(JSON.stringify(body));
};

const readBody = (req) => new Promise((resolve) => {
  let body = '';
  req.on('data', (chunk) => { body += chunk; });
  req.on('end', () => resolve(body));
});

export function connectorFakes() {
  return {
    name: 'uim-connector-fakes',
    configureServer(server) {
      const io = new Server(server.httpServer, { path: '/api/v1/uim/socket.io' });
      // The bundled client calls io(notifierServerEndpoint): the endpoint path
      // becomes the namespace, matching backend/uim_connector/notifier.py.
      const ns = io.of('/api/v1/uim');
      ns.use((socket, next) => {
        if (typeof socket.handshake.auth?.token === 'string') return next();
        socket.emit('unauthenticated');
        next(new Error('authentication failed'));
      });
      // Mirrors UimNotifier: remember the latest lifecycle envelope per room
      // and replay it to a joiner before the join ack.
      const remembered = new Map();
      ns.on('connection', (socket) => {
        record('WS', 'connect', 200);
        socket.on('join-conversation', (name, ack) => {
          record('WS', `join-conversation ${name}`, 200);
          socket.join(room(name));
          // Mirrors UimNotifier: the standby room answers any join with a
          // synthetic CONVERSATION_STARTED; real rooms replay the remembered
          // lifecycle envelope instead.
          if (room(name) === room(STANDBY)) {
            const now = new Date().toISOString();
            const envelope = {
              conversation_name: room(STANDBY),
              data: JSON.stringify({type: 'CONVERSATION_STARTED', conversation: STANDBY}),
              data_type: 'conversation-lifecycle-event',
              publish_time: now, message_id: 'standby', ack_time: now,
            };
            record('WS', `emit conversation-lifecycle-event standby room=${ns.adapter.rooms.get(room(STANDBY))?.size ?? 0}`, 200);
            socket.emit('conversation-lifecycle-event', envelope);
          } else {
            const last = remembered.get(room(name));
            if (last) socket.emit('conversation-lifecycle-event', last);
          }
          if (typeof ack === 'function') ack(true, room(name));
        });
        socket.on('leave-conversation', (name, ack) => {
          socket.leave(room(name));
          if (typeof ack === 'function') ack(true, room(name));
        });
        socket.on('disconnect', (reason) => record('WS', `disconnect ${reason}`, 200));
      });
      server.middlewares.use(async (req, res, next) => {
        const url = new URL(req.url ?? '/', 'http://harness.local');
        if (url.pathname === '/api/v1/uim/notifier-token' && req.method === 'POST')
          return send(res, 200, { token: 'harness-token', conversationProfile: PROFILE, standbyConversation: STANDBY });
        if (url.pathname === '/replay-api/proxy-log' && req.method === 'GET')
          return send(res, 200, proxyLog);
        if (url.pathname === '/replay-api/emit' && req.method === 'POST') {
          const { data_type: type, data, conversation: convName } = JSON.parse(await readBody(req));
          const target = convName ?? CONVERSATION;
          const size = ns.adapter.rooms.get(room(target))?.size ?? 0;
          record('WS', `emit ${type} ${target.split('/').pop()} room=${size}`, 200);
          const envelope = {
            conversation_name: room(target), data,
            data_type: type, publish_time: new Date().toISOString(),
            message_id: `harness-${Date.now()}`, ack_time: new Date().toISOString(),
          };
          if (type === 'conversation-lifecycle-event') {
            const parsed = JSON.parse(data);
            if (parsed?.type === 'CONVERSATION_FINISHED') remembered.delete(room(target));
            else remembered.set(room(target), envelope);
          }
          ns.to(room(target)).emit(type, envelope);
          return send(res, 200, { ok: true });
        }
        if (url.pathname.startsWith('/api/v1/uim/df')) {
          const path = decodeURIComponent(
            url.pathname.replace(/^\/api\/v1\/uim\/df(\/v2beta1)?/, '').replace(/^\//, ''),
          );
          const tail = path.startsWith(`${PARENT}/`) ? path.slice(PARENT.length + 1) : path;
          const requestBody = await readBody(req);
          // Mirrors proxy.py: standby is answered locally; writes conflict.
          if (tail.startsWith('conversations/standby') &&
              !(req.method === 'GET' || (req.method === 'PATCH' && /participants\/[A-Za-z0-9_-]+$/.test(tail)))) {
            record(req.method, path, 409);
            return send(res, 409, { detail: 'standby' });
          }
          const allowed = req.method === 'GET' ? READ_TAIL.test(tail)
            : req.method === 'POST' ? WRITE_TAIL.test(tail)
            : req.method === 'PATCH' && PATCH_TAIL.test(tail);
          if (!allowed) {
            record(req.method, path, 403, requestBody || undefined);
            return send(res, 403, { error: 'forbidden' });
          }
          const body = reply(tail, req.method, requestBody);
          record(req.method, path, body === null ? 404 : 200, requestBody || undefined);
          return body === null ? send(res, 404, { error: 'not found' }) : send(res, 200, body);
        }
        next();
      });
    },
  };
}
