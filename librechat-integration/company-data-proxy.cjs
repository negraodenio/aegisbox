'use strict';

/**
 * Add-on for the native LibreChat "Documentos da empresa" page.
 *
 * Register BEFORE express.json()/urlencoded() and other body parsers:
 *   app.use('/api/company-data', require('./company-data-proxy.cjs')());
 *
 * Express removes the mount prefix from req.url. This module deliberately uses
 * only that relative, strictly allowlisted path, never originalUrl, a query URL,
 * a client host, or a body-supplied namespace. It does NOT replace passport or
 * implement another login: the backend validates each bearer at /api/user.
 * Node's native HTTP/HTTPS + Transform are the only runtime dependencies.
 */
const http = require('node:http');
const https = require('node:https');
const { Transform } = require('node:stream');
const { createUsersAdminRouter } = require('./users-admin-router.cjs');

const UPLOAD_LIMIT = 105 * 1024 * 1024;
const CONTENT_LIMIT = 512 * 1024;
const OTHER_LIMIT = 128 * 1024;
const BEARER = /^Bearer ([A-Za-z0-9._~+/-]+=*)$/i;
const ID = '[a-fA-F0-9]{32}';
const AEGIS_ID = '[a-zA-Z0-9_-]{2,64}';
const MODEL_SEG = '[A-Za-z0-9._:-]{1,128}';
const ROUTES = [
  [/^\/me$/, ['GET']],
  [/^\/documents$/, ['GET', 'POST']],
  [/^\/documents\?scope=(?:all|corporate|personal|reference)$/, ['GET']],
  [/^\/documents\/templates$/, ['GET']],
  [/^\/documents\/(?:compare|compare-redline-docx|generate|export-docx|export-pdf)$/, ['POST']],
  [new RegExp(`^/documents/${ID}/validate$`), ['POST']],
  [new RegExp(`^/documents/${ID}/validation-export(?:\\?format=(?:docx|md|pdf|redline_docx))?$`), ['GET']],
  [new RegExp(`^/documents/${ID}/xray$`), ['GET']],
  [new RegExp(`^/documents/${ID}/content$`), ['GET', 'PUT']],
  [new RegExp(`^/documents/${ID}/apply-corrections$`), ['POST']],
  [new RegExp(`^/documents/${ID}/versions$`), ['GET']],
  [new RegExp(`^/documents/${ID}/versions/[1-9][0-9]{0,3}/restore$`), ['POST']],
  [new RegExp(`^/documents/${ID}/versions/[1-9][0-9]{0,3}/redline-docx(?:\\?against=[1-9][0-9]{0,3})?$`), ['GET']],
  [new RegExp(`^/documents/${ID}/placeholders$`), ['GET']],
  [new RegExp(`^/documents/${ID}/fill-template$`), ['POST']],
  [new RegExp(`^/documents/${ID}/group$`), ['PATCH']],
  [new RegExp(`^/documents/${ID}/deposit-preview$`), ['POST']],
  [new RegExp(`^/documents/${ID}/deposit$`), ['POST']],
  [/^\/vault\/transparency$/, ['GET']],
  [/^\/offboarding\/[a-fA-F0-9]{24}\/(?:export-zip|erase)$/, ['POST']],
  [new RegExp(`^/offboarding/certificates/${AEGIS_ID}/pdf$`), ['GET']],
  [/^\/groups$/, ['GET', 'POST']],
  [new RegExp(`^/groups/${AEGIS_ID}$`), ['DELETE']],
  [new RegExp(`^/groups/${AEGIS_ID}/members$`), ['POST']],
  [new RegExp(`^/groups/${AEGIS_ID}/members/[a-fA-F0-9]{24}$`), ['DELETE']],
  [/^\/auth\/mfa\/status$/, ['GET']],
  [/^\/auth\/mfa\/policy$/, ['GET', 'PATCH']],
  [/^\/auth\/mfa\/(?:enroll|verify)$/, ['POST']],
  [/^\/control-center\/usage-report(?:\?days=[1-9][0-9]{0,2})?$/, ['GET']],
  [new RegExp(`^/documents/${ID}$`), ['DELETE']],
  [new RegExp(`^/documents/${ID}/retry$`), ['POST']],
  [new RegExp(`^/documents/${ID}/download$`), ['GET']],
  [/^\/control-center$/, ['GET']],
  [/^\/control-center\/(?:infrastructure|models|knowledge)$/, ['GET']],
  [/^\/control-center\/models\/active-chat$/, ['POST']],
  [new RegExp(`^/control-center/models/${MODEL_SEG}$`), ['DELETE']],
  [/^\/control-center\/rag\/evaluate$/, ['POST']],
  [/^\/control-center\/security$/, ['GET']],
  [/^\/control-center\/security\/(?:targets|sboms|correlations)$/, ['GET']],
  [/^\/control-center\/security\/scans$/, ['POST']],
  [/^\/control-center\/security\/jobs(?:\?limit=(?:[1-9][0-9]?|1[0-9]{2}|200))?$/, ['GET']],
  [/^\/control-center\/security\/findings(?:\?[A-Za-z0-9_=&%-]{1,200})?$/, ['GET']],
  [new RegExp(`^/control-center/security/findings/${AEGIS_ID}$`), ['PATCH']],
  [/^\/control-center\/security\/ingest\/(?:wazuh|suricata|zeek)$/, ['POST']],
  [/^\/control-center\/ai-security$/, ['GET']],
  [/^\/control-center\/ai-security\/assessments$/, ['POST']],
  [new RegExp(`^/control-center/ai-security/assessments/${AEGIS_ID}$`), ['GET']],
  [/^\/control-center\/compliance$/, ['GET']],
  [new RegExp(`^/control-center/compliance/controls/${AEGIS_ID}$`), ['PATCH']],
  [new RegExp(`^/control-center/compliance/controls/${AEGIS_ID}/evidence$`), ['POST']],
  [/^\/control-center\/compliance\/report(?:\?format=(?:json|markdown))?$/, ['GET']],
  [/^\/control-center\/sovereignty$/, ['GET']],
  [/^\/control-center\/sovereignty\/records$/, ['POST']],
  [new RegExp(`^/control-center/sovereignty/records/${AEGIS_ID}$`), ['PATCH']],
  [/^\/control-center\/platform\/config$/, ['GET', 'PATCH']],
  [/^\/control-center\/export\/(?:config|diagnostics)$/, ['GET']],
  [/^\/control-center\/audit(?:\?(?:(?:limit=(?:[1-9][0-9]?|1[0-9]{2}|200)|offset=(?:0|[1-9][0-9]{0,4}|100000)|source=[a-z_]{1,32}|q=[A-Za-z0-9._:@%+-]{1,64})(?:&(?:limit=(?:[1-9][0-9]?|1[0-9]{2}|200)|offset=(?:0|[1-9][0-9]{0,4}|100000)|source=[a-z_]{1,32}|q=[A-Za-z0-9._:@%+-]{1,64})){0,3}))?$/, ['GET']],
  [/^\/knowledge\/(?:health|statistics(?:\?[A-Za-z0-9_.=&%-]{1,240})?)$/, ['GET']],
  [/^\/knowledge\/entities(?:\?[A-Za-z0-9_.=&%-]{1,240})?$/, ['GET']],
  [/^\/knowledge\/entities\/search$/, ['POST']],
  [new RegExp(`^/knowledge/entities/${AEGIS_ID}$`), ['GET']],
  [new RegExp(`^/knowledge/entities/${AEGIS_ID}/status$`), ['PATCH']],
  [new RegExp(`^/knowledge/entities/${AEGIS_ID}/(?:relationships|evidence)(?:\\?[A-Za-z0-9_.=&%-]{1,160})?$`), ['GET']],
  [/^\/knowledge\/graph\/(?:traverse|path|query)$/, ['POST']],
  [/^\/knowledge\/extraction\/jobs(?:\?limit=(?:[1-9][0-9]?|1[0-9]{2}|200))?$/, ['GET']],
  [new RegExp(`^/knowledge/extraction/jobs/${AEGIS_ID}$`), ['GET']],
  [new RegExp(`^/knowledge/extraction/${ID}$`), ['POST']],
  [/^\/knowledge\/(?:graphrag\/search|impact\/analyze)$/, ['POST']],
  [/^\/document-intelligence\/(?:analyze|compare)$/, ['POST']],
  [/^\/document-intelligence\/jobs(?:\?limit=(?:[1-9][0-9]?|1[0-9]{2}|200))?$/, ['GET']],
  [new RegExp(`^/document-intelligence/jobs/${AEGIS_ID}$`), ['GET']],
  [new RegExp(`^/document-intelligence/findings/${AEGIS_ID}$`), ['GET']],
  [new RegExp(`^/document-intelligence/findings/${AEGIS_ID}/decision$`), ['POST']],
  [/^\/adaptive-ingestion\/status$/, ['GET']],
  [/^\/adaptive-ingestion\/config$/, ['GET', 'PATCH']],
  [/^\/adaptive-ingestion\/(?:pause|resume|benchmark)$/, ['POST']],
  [/^\/adaptive-ingestion\/jobs(?:\?limit=(?:[1-9][0-9]?|1[0-9]{2}|200))?$/, ['GET']],
  [new RegExp(`^/adaptive-ingestion/units/${AEGIS_ID}$`), ['GET']],
  [new RegExp(`^/adaptive-ingestion/ingest/${ID}$`), ['POST']],
  [/^\/users$/, ['GET', 'POST']],
  [/^\/users\/invites$/, ['GET', 'POST']],
  [/^\/users\/invites\/accept$/, ['POST']],
  [/^\/users\/invites\/inv-[a-fA-F0-9]{16}$/, ['DELETE']],
  [/^\/users\/recovery-codes\/regenerate$/, ['POST']],
  [/^\/users\/recover$/, ['POST']],
  [/^\/users\/[a-fA-F0-9]{24}$/, ['DELETE']],
  [/^\/users\/[a-fA-F0-9]{24}\/role$/, ['PATCH']],
  [/^\/users\/[a-fA-F0-9]{24}\/(?:suspend|conversations-export)$/, ['POST']],
  [/^\/updates\/status$/, ['GET']],
  [/^\/updates\/policy$/, ['PATCH']],
  [/^\/updates\/import-usb$/, ['POST']],
  [/^\/updates\/pending\/[a-zA-Z0-9][a-zA-Z0-9._-]{2,95}\/(?:schedule|approve|defer)$/, ['POST']],
  [/^\/updates\/pin$/, ['POST']],
  [/^\/updates\/check-now$/, ['POST']],
  [/^\/updates\/rollback\/snap-[a-zA-Z0-9-]{8,40}$/, ['POST']],
  [/^\/updates\/notices\/ntc-[a-fA-F0-9]{10}\/ack$/, ['POST']],
  [/^\/support\/diagnostics\/preview$/, ['GET']],
  [/^\/support\/sessions$/, ['GET', 'POST']],
  [/^\/support\/sessions\/access$/, ['POST']],
  [/^\/support\/sessions\/sup-[a-fA-F0-9]{12}\/revoke$/, ['POST']],
  [/^\/support\/tunnel$/, ['GET']],
  [/^\/support\/tunnel\/open$/, ['POST']],
  [/^\/support\/tunnel\/close$/, ['POST']],
  [/^\/support\/alerts$/, ['GET']],
  [/^\/support\/alerts\/policy$/, ['PATCH']],
  [/^\/support\/monthly-report(?:\?[A-Za-z0-9_.=&%-]{1,120})?$/, ['GET']],
];
const RESPONSE_HEADERS = ['content-type', 'content-disposition', 'content-length', 'cache-control'];
const MESSAGES = {
  400: 'Pedido inválido.',
  401: 'Inicie sessão no LibreChat para aceder aos documentos da empresa.',
  403: 'Origem ou cabeçalho de proteção CSRF não autorizado.',
  404: 'Rota documental não encontrada.',
  405: 'Método não permitido nesta rota documental.',
  413: 'Pedido demasiado grande. O limite total de carregamento é 105 MiB.',
  502: 'A biblioteca de documentos está temporariamente indisponível. Tente novamente.',
};

/** Reject duplicated credentials/CSRF/length headers rather than relying on
 * Node's header joining rules (Authorization in particular can discard a copy).
 * No incoming header is copied wholesale: the small allowlist below is explicit.
 */
function singleHeader(req, name) {
  let count = 0;
  for (let i = 0; i < req.rawHeaders.length; i += 2) {
    if (req.rawHeaders[i].toLowerCase() === name) count += 1;
  }
  return count > 1 ? null : req.headers[name];
}

function originOf(value) {
  if (typeof value !== 'string' || value !== value.trim()) throw new Error('Invalid origin');
  const parsed = new URL(value);
  if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password ||
      !parsed.hostname || !['', '/'].includes(parsed.pathname) || parsed.search || parsed.hash) {
    throw new Error('Invalid origin');
  }
  // URL() normalizes dot segments/backslashes, so also require an origin-only
  // spelling. A trailing slash is tolerated for configured public URLs only.
  if (!/^https?:\/\/[^/?#\\\s]+\/?$/i.test(value)) throw new Error('Invalid origin');
  return parsed.origin;
}

function positiveMillis(value, fallback) {
  if (value === undefined) return fallback;
  if (!Number.isSafeInteger(value) || value < 1) throw new Error('Invalid proxy timeout configuration');
  return value;
}

function buildAllowedOrigins(primaryValue, extraRaw = '') {
  const allowed = new Set();
  const addWithLoopbackSibling = (raw) => {
    const norm = originOf(raw);
    allowed.add(norm);
    const parsed = new URL(norm);
    if (parsed.hostname === 'localhost') {
      parsed.hostname = '127.0.0.1';
      allowed.add(parsed.origin);
    } else if (parsed.hostname === '127.0.0.1') {
      parsed.hostname = 'localhost';
      allowed.add(parsed.origin);
    }
  };
  addWithLoopbackSibling(primaryValue);
  if (typeof extraRaw === 'string' && extraRaw.trim()) {
    for (const part of extraRaw.split(',')) {
      const trimmed = part.trim();
      if (trimmed) addWithLoopbackSibling(trimmed);
    }
  }
  return allowed;
}

module.exports = function createCompanyDataProxy(options = {}) {
  // Trusted server-side configuration ONLY. Invalid configuration fails startup
  // with a generic message; requests never choose the upstream or any secrets.
  const upstreamValue = options.upstream || process.env.TTD_API_URL || 'http://talk_data:8000';
  let upstream;
  let allowedOrigins;
  try {
    upstream = new URL(upstreamValue);
    originOf(upstreamValue);
    allowedOrigins = buildAllowedOrigins(
      options.publicUrl || process.env.TTD_PUBLIC_URL || 'http://localhost:3080',
      options.allowedOrigins ?? process.env.TTD_ALLOWED_ORIGINS ?? '',
    );
  } catch (_) {
    throw new Error('Invalid company-data proxy server configuration');
  }
  const transport = upstream.protocol === 'https:' ? https : http;
  const timeoutMs = positiveMillis(options.timeoutMs, 60_000); // connection/socket inactivity
  const maxDurationMs = positiveMillis(options.maxDurationMs, 300_000); // DNS, upload + download wall clock
  const usersHandler = options.usersHandler || createUsersAdminRouter();

  return function companyDataProxy(req, res) {
    let outgoing;
    let incoming;
    let meter;
    let timer;
    let finished = false;

    function stopStreams() {
      if (meter) {
        req.unpipe(meter);
        meter.unpipe();
        meter.destroy();
      }
      if (outgoing) outgoing.destroy();
      if (incoming) incoming.destroy();
      if (timer) clearTimeout(timer);
    }

    // Errors contain fixed user-facing text, never err.message, URLs, bearer,
    // cookie, environment variables, response internals, or upstream stack traces.
    // Do not drain an arbitrarily large rejected body: finish the error response
    // and close its connection. Valid streaming bodies still use backpressure.
    function fail(status) {
      if (finished) return;
      finished = true;
      stopStreams();
      req.pause();
      if (res.headersSent) {
        res.destroy(); // a partial binary download must fail, not masquerade as complete
        return;
      }
      for (const name of RESPONSE_HEADERS) res.removeHeader(name);
      const body = Buffer.from(JSON.stringify({ detail: MESSAGES[status] || MESSAGES[502] }));
      res.statusCode = status;
      res.setHeader('Content-Type', 'application/json; charset=utf-8');
      res.setHeader('Content-Length', String(body.length));
      res.setHeader('Cache-Control', 'no-store');
      res.setHeader('Connection', 'close');
      res.once('finish', () => { if (!req.complete) req.destroy(); });
      res.end(body);
    }

    // Only invite acceptance and recovery code reset may run without a Bearer session.
    // Strict Origin + X-TTD-Client CSRF checks and body limits still apply to every route.
    const isPublicUserAction =
      req.method === 'POST' && ['/users/invites/accept', '/users/recover'].includes(req.url);
    const authorization = singleHeader(req, 'authorization');
    if (!isPublicUserAction && (typeof authorization !== 'string' || authorization.length > 16007 || !BEARER.test(authorization))) {
      fail(401);
      return;
    }
    const route = typeof req.url === 'string' && ROUTES.find(([pattern]) => pattern.test(req.url));
    if (!route) { fail(404); return; }
    if (!route[1].includes(req.method)) { fail(405); return; }

    const isMutation = ['POST', 'DELETE', 'PATCH', 'PUT'].includes(req.method);
    const client = singleHeader(req, 'x-ttd-client');
    const requestOrigin = singleHeader(req, 'origin');
    try {
      if (requestOrigin === null || (requestOrigin !== undefined && !allowedOrigins.has(originOf(requestOrigin))) ||
          (isMutation && (requestOrigin === undefined || client !== 'library'))) {
        fail(403);
        return;
      }
    } catch (_) { fail(403); return; }
    if (client === null) { fail(403); return; }

    const isContentWrite =
      (req.method === 'POST' && ['/documents/generate', '/documents/export-docx', '/documents/export-pdf'].includes(req.url)) ||
      (req.method === 'PUT' && new RegExp(`^/documents/${ID}/content$`).test(req.url)) ||
      (req.method === 'POST' && new RegExp(`^/documents/${ID}/fill-template$`).test(req.url)) ||
      (req.method === 'POST' && /^\/offboarding\/[a-fA-F0-9]{24}\/export-zip$/.test(req.url));
    const limit = req.method === 'POST' && req.url === '/documents' ? UPLOAD_LIMIT : (isContentWrite ? CONTENT_LIMIT : OTHER_LIMIT);
    const length = singleHeader(req, 'content-length');
    if (length === null || (length !== undefined && !/^(0|[1-9][0-9]*)$/.test(length))) {
      fail(400);
      return;
    }
    if (length !== undefined && (!Number.isSafeInteger(Number(length)) || Number(length) > limit)) {
      fail(413);
      return;
    }
    const contentType = singleHeader(req, 'content-type');
    if (contentType === null) { fail(400); return; }
    // Registering after a parser could silently forward an empty multipart body.
    // Fail closed instead; the correct registration preserves the raw byte stream.
    if (req.readableEnded && (Number(length || 0) > 0 || req.headers['transfer-encoding'])) {
      fail(502);
      return;
    }

    if (req.url === '/users' || req.url.startsWith('/users/')) {
      if (authorization) req.headers.authorization = authorization;
      Promise.resolve(usersHandler(req, res)).catch(() => fail(502));
      return;
    }

    const headers = { authorization };
    if (contentType !== undefined) headers['content-type'] = contentType; // preserve multipart boundary verbatim
    if (length !== undefined) headers['content-length'] = length;
    if (requestOrigin !== undefined) headers.origin = requestOrigin;
    if (client === 'library') headers['x-ttd-client'] = client; // NEVER manufacture CSRF trust
    // Deliberately absent: Cookie, Set-Cookie, Host, X-TTD-User-ID, entity/namespace,
    // service keys, X-Forwarded-*, arbitrary browser headers, and CORS headers.

    req.once('aborted', () => { finished = true; stopStreams(); });
    req.once('error', () => { finished = true; stopStreams(); res.destroy(); });
    res.once('close', () => {
      if (!res.writableFinished) { finished = true; stopStreams(); }
    });
    res.once('finish', () => {
      finished = true;
      stopStreams();
      if (!req.complete) req.destroy(); // backend rejected before upload completed
    });

    try {
      outgoing = transport.request({
        protocol: upstream.protocol,
        hostname: upstream.hostname,
        port: upstream.port || undefined,
        method: req.method,
        path: '/api' + req.url,
        headers,
        agent: false, // no ambient agent/proxy credentials and no redirects
      }, (response) => {
        if (finished) { response.destroy(); return; }
        incoming = response;
        // Upstream auth/client statuses survive unchanged. Infrastructure errors,
        // redirects and unexpected statuses become a safe 502, without their body.
        const status = response.statusCode;
        if (!((status >= 200 && status < 300) || (status >= 400 && status < 500))) {
          fail(502);
          return;
        }
        res.statusCode = status;
        for (const name of RESPONSE_HEADERS) {
          const value = response.headers[name];
          if (typeof value === 'string') res.setHeader(name, value);
        }
        if (!res.hasHeader('Cache-Control')) res.setHeader('Cache-Control', 'no-store');
        response.once('aborted', () => fail(502));
        response.once('error', () => fail(502));
        // HTTP transport handles byte framing; pipe preserves binary downloads and
        // backpressure. Upstream CSP/frame policies, cookies and secrets stay out.
        response.pipe(res);
      });
      outgoing.once('error', () => fail(502));
      outgoing.setTimeout(timeoutMs, () => fail(502));
      timer = setTimeout(() => fail(502), maxDurationMs);
      timer.unref();
      let total = 0;
      meter = new Transform({
        transform(chunk, encoding, callback) {
          total += chunk.length;
          if (total > limit) {
            fail(413); // chunked uploads have the SAME ceiling as Content-Length
            callback(new Error('Body limit exceeded'));
            return;
          }
          callback(null, chunk);
        },
      });
      meter.once('error', () => { if (!finished) fail(502); });
      req.pipe(meter).pipe(outgoing);
    } catch (_) {
      fail(502);
    }
  };
};
