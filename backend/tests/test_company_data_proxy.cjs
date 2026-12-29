'use strict';

/**
 * Run with Node 24: node --test backend/tests/test_company_data_proxy.cjs
 *
 * This intentionally uses REAL listening HTTP servers, not mocked request/stream
 * objects and not Express. The front server reproduces Express's mount-prefix
 * removal; the upstream is a local stub. Multipart framing, backpressure, native
 * header normalization, early errors and socket lifecycle therefore run through
 * precisely the transport used by the production add-on.
 *
 * Every request has a finite deadline. Teardown closes tracked sockets (including
 * hung upstreams), and all async server callbacks are caught so a failure cannot
 * leave the test runner waiting forever or become an unhandled rejection.
 */
const assert = require('node:assert/strict');
const http = require('node:http');
const { once } = require('node:events');
const { test } = require('node:test');
const createProxy = require('../../librechat-integration/company-data-proxy.cjs');

const PREFIX = '/api/company-data';
const AUTH = 'Bearer native-access-token';
const ORIGIN = 'http://localhost:3080';
const ID = '0123456789abcdef0123456789abcdef';
const MUTATION = { origin: ORIGIN, 'x-ttd-client': 'library' };
const SAFE_502 = 'A biblioteca de documentos está temporariamente indisponível. Tente novamente.';

function trackSockets(server) {
  const sockets = new Set();
  server.on('connection', (socket) => {
    sockets.add(socket);
    socket.once('close', () => sockets.delete(socket));
  });
  return async () => {
    for (const socket of sockets) socket.destroy();
    if (server.listening) await new Promise((resolve) => server.close(resolve));
  };
}

/** Resolve even on a rejected/aborted upload; assertions belong in the test, not
 * in uncaught server event callbacks. Large-limit tests can discard body bytes. */
function readBody(req, retain = true) {
  return new Promise((resolve) => {
    let done = false;
    let bytes = 0;
    const chunks = [];
    const finish = (complete) => {
      if (done) return;
      done = true;
      resolve({ complete, bytes, body: retain ? Buffer.concat(chunks) : null });
    };
    req.on('data', (chunk) => { bytes += chunk.length; if (retain) chunks.push(chunk); });
    req.once('end', () => finish(true));
    req.once('aborted', () => finish(false));
    req.once('error', () => finish(false));
    req.once('close', () => { if (!req.complete) finish(false); });
  });
}

async function start(t, handler, options = {}) {
  const calls = [];
  const callbackErrors = [];
  const backend = http.createServer((req, res) => {
    const observation = { method: req.method, url: req.url, headers: { ...req.headers }, rawHeaders: [...req.rawHeaders] };
    calls.push(observation);
    req.on('error', () => {}); // Expected for size rejection and disconnect tests.
    Promise.resolve().then(() => handler(req, res, observation)).catch((error) => {
      callbackErrors.push(error);
      res.destroy();
    });
  });
  const stopBackend = trackSockets(backend);
  backend.listen(0, '127.0.0.1');
  await once(backend, 'listening');
  const middleware = createProxy({
    upstream: `http://127.0.0.1:${backend.address().port}`,
    publicUrl: ORIGIN, timeoutMs: 1_000, maxDurationMs: 3_000, ...options,
  });
  const front = http.createServer((req, res) => {
    if (req.url === PREFIX || req.url.startsWith(PREFIX + '/')) {
      req.url = req.url.slice(PREFIX.length) || '/';
      if (options.consumeBeforeProxy) {
        // Reproduce an incorrect parser-first registration with a real stream.
        readBody(req).then(() => middleware(req, res)).catch((error) => {
          callbackErrors.push(error);
          res.destroy();
        });
      } else { middleware(req, res); }
    } else { res.writeHead(404); res.end(); }
  });
  const stopFront = trackSockets(front);
  front.listen(0, '127.0.0.1');
  await once(front, 'listening');
  t.after(async () => {
    await Promise.all([stopFront(), stopBackend()]);
    assert.deepEqual(callbackErrors, [], 'async stub callbacks must not fail silently');
  });
  return { port: front.address().port, calls, backend, front };
}

/** A response/end/aborted/error can race. Settle once and ALWAYS clear timers.
 * For chunked tests, stop writing immediately on any final response; rejected
 * bodies must not continue feeding a socket after the bridge has closed it. */
function request(port, options = {}) {
  const { path = '/me', method = 'GET', body, chunks, auth = true, deadlineMs = 5_000 } = options;
  const headers = { connection: 'close', ...(auth ? { authorization: AUTH } : {}), ...options.headers };
  for (const name of Object.keys(headers)) if (headers[name] === undefined) delete headers[name];
  return new Promise((resolve, reject) => {
    let settled = false;
    let writing = true;
    const finish = (error, result) => {
      if (settled) return;
      settled = true;
      writing = false;
      clearTimeout(deadline);
      if (error) reject(error); else resolve(result);
    };
    const req = http.request({ hostname: '127.0.0.1', port, path: PREFIX + path, method, headers }, (res) => {
      writing = false;
      const parts = [];
      res.on('data', (chunk) => parts.push(chunk));
      res.once('end', () => finish(null, { status: res.statusCode, headers: res.headers, body: Buffer.concat(parts) }));
      res.once('aborted', () => finish(new Error('Response aborted')));
      res.once('error', (error) => finish(error));
    });
    const deadline = setTimeout(() => {
      const error = new Error('Test HTTP request deadline exceeded');
      req.destroy(error);
      finish(error); // Do not depend on which stream emits the eventual error.
    }, deadlineMs);
    req.on('error', (error) => finish(error));
    if (chunks) {
      const iterator = chunks[Symbol.iterator]();
      function pump() {
        try {
          while (writing && !req.destroyed) {
            const next = iterator.next();
            if (next.done) { req.end(); return; }
            if (!req.write(next.value)) { req.once('drain', pump); return; }
          }
        } catch (error) { req.destroy(error); finish(error); }
      }
      pump();
    } else { req.end(body); }
  });
}

function json(response) { return JSON.parse(response.body.toString('utf8')); }
async function echo(req, res, observation) {
  Object.assign(observation, await readBody(req));
  if (!observation.complete) return;
  res.writeHead(200, { 'content-type': 'application/json' });
  res.end('{"ok":true}');
}
function assertSafe502(response) {
  assert.equal(response.status, 502);
  assert.deepEqual(json(response), { detail: SAFE_502 });
  assert.equal(response.headers['cache-control'], 'no-store');
  assert.equal(Number(response.headers['content-length']), response.body.length);
  for (const name of ['set-cookie', 'location', 'x-secret', 'access-control-allow-origin']) {
    assert.equal(response.headers[name], undefined);
  }
}


test('multipart upload preserves exact bytes, boundary and ONLY allowlisted identity headers', { timeout: 8_000 }, async (t) => {
  const env = await start(t, echo);
  const boundary = '----CompanyDataBoundary0aB_-';
  const multipart = Buffer.concat([
    Buffer.from(`--${boundary}\r\nContent-Disposition: form-data; name="files"; filename="dados_ação.pdf"\r\nContent-Type: application/pdf\r\n\r\n`),
    Buffer.from([0x25, 0x50, 0x44, 0x46, 0x2d, 0x00, 0xff, 0x80, 0x0d, 0x0a]),
    Buffer.from(`\r\n--${boundary}--\r\n`),
  ]);
  const contentType = `multipart/form-data; boundary=${boundary}`;
  const response = await request(env.port, { method: 'POST', path: '/documents', body: multipart, headers: {
    ...MUTATION, 'content-type': contentType, 'content-length': String(multipart.length),
    cookie: 'refreshToken=PRIVATE_COOKIE; ttd_session=PRIVATE_SESSION',
    host: 'attacker.example', 'x-ttd-user-id': 'ATTACKER_USER',
    'x-ttd-service-key': 'PRIVATE_SERVICE_KEY', 'x-api-key': 'PRIVATE_API_KEY',
    'x-ttd-namespace': 'public', 'x-entity-id': 'attacker',
    'x-forwarded-for': '203.0.113.1', 'x-forwarded-host': 'attacker.example',
    'x-forwarded-proto': 'https', 'proxy-authorization': 'Bearer PRIVATE_PROXY',
    'user-agent': 'PRIVATE_BROWSER', referer: 'http://private.example',
  } });
  assert.equal(response.status, 200);
  assert.equal(env.calls.length, 1);
  const call = env.calls[0];
  assert.equal(call.method, 'POST');
  assert.equal(call.url, '/api/documents');
  assert.deepEqual(call.body, multipart);
  assert.equal(call.headers.authorization, AUTH);
  assert.equal(call.headers['content-type'], contentType);
  assert.equal(call.headers['content-length'], String(multipart.length));
  assert.equal(call.headers.origin, ORIGIN);
  assert.equal(call.headers['x-ttd-client'], 'library');
  assert.match(call.headers.host, /^127\.0\.0\.1:\d+$/);
  assert.deepEqual(Object.keys(call.headers).sort(),
    ['authorization', 'connection', 'content-length', 'content-type', 'host', 'origin', 'x-ttd-client'].sort());
  assert.doesNotMatch(JSON.stringify(call.headers), /PRIVATE_|ATTACKER_|attacker\.example/);
});

test('chunked multipart bytes and content-type survive native streaming unchanged', async (t) => {
  const env = await start(t, echo);
  const pieces = [Buffer.from('--ttd\r\n'), Buffer.from([0x00, 0xff, 0x80]), Buffer.from('\r\n--ttd--\r\n')];
  const response = await request(env.port, { method: 'POST', path: '/documents', chunks: pieces,
    headers: { ...MUTATION, 'content-type': 'multipart/form-data; boundary="ttd"' } });
  assert.equal(response.status, 200);
  assert.deepEqual(env.calls[0].body, Buffer.concat(pieces));
  assert.equal(env.calls[0].headers['content-type'], 'multipart/form-data; boundary="ttd"');
  assert.equal(env.calls[0].headers['content-length'], undefined);
  assert.equal(env.calls[0].headers['transfer-encoding'], 'chunked');
});

test('parser-first registration fails closed instead of silently forwarding an empty multipart body', async (t) => {
  const env = await start(t, echo, { consumeBeforeProxy: true });
  const body = Buffer.from('--raw\r\nEXACT MULTIPART BYTES\r\n--raw--\r\n');
  const response = await request(env.port, { method: 'POST', path: '/documents', body,
    headers: { ...MUTATION, 'content-type': 'multipart/form-data; boundary=raw', 'content-length': String(body.length) } });
  assertSafe502(response);
  assert.equal(env.calls.length, 0);
});

test('missing, malformed and duplicated bearers return 401 without reaching backend', async (t) => {
  const env = await start(t, echo);
  const values = [undefined, '', 'Basic abc', 'Bearer', 'Bearer a b', 'Bearer a, Bearer b',
    'Bearer ' + 'a'.repeat(16001), ['Bearer a', 'Bearer b']];
  for (const value of values) {
    const response = await request(env.port, { headers: { authorization: value, cookie: 'refreshToken=VALID_COOKIE' } });
    assert.equal(response.status, 401, String(value));
    assert.doesNotMatch(response.body.toString(), /VALID_COOKIE|Bearer/);
  }
  assert.equal(env.calls.length, 0);
});

test('expired but syntactically valid bearer preserves backend 401; it never becomes service-key auth', async (t) => {
  const env = await start(t, async (req, res, call) => {
    Object.assign(call, await readBody(req));
    res.writeHead(401, { 'content-type': 'application/json', 'set-cookie': 'PRIVATE=secret', 'x-secret': 'PRIVATE' });
    res.end('{"detail":"Sessão expirada."}');
  });
  const response = await request(env.port, { headers: { authorization: 'Bearer expired-token', cookie: 'refreshToken=VALID' } });
  assert.equal(response.status, 401);
  assert.equal(env.calls[0].headers.authorization, 'Bearer expired-token');
  assert.equal(env.calls[0].headers.cookie, undefined);
  assert.equal(response.headers['set-cookie'], undefined);
  assert.equal(response.headers['x-secret'], undefined);
});

test('exact method/UUID route allowlist cannot reach auth, gateway or encoded traversal paths', async (t) => {
  const env = await start(t, echo);
  const permitted = [['GET', '/me'], ['GET', '/documents'], ['POST', '/documents'],
    ['DELETE', `/documents/${ID}`], ['POST', `/documents/${ID}/retry`],
    ['GET', `/documents/${ID}/download`], ['GET', `/documents/${ID.toUpperCase()}/download`]];
  for (const [method, path] of permitted) {
    assert.equal((await request(env.port, { method, path, headers: MUTATION })).status, 200, path);
  }
  assert.deepEqual(env.calls.map((call) => [call.method, call.url]), permitted.map(([method, path]) => [method, '/api' + path]));
  const denied = ['/login', '/logout', '/ask', '/v1/models', '/api/auth/login', '/',
    '/documents/', '/documents?entity_id=public', '/me?url=http://evil.example',
    '/documents/' + ID.slice(1) + '/download', '/documents/' + ID + '0/download',
    '/documents/not-a-uuid/download', '/documents/../../api/auth/login',
    '/documents/%2e%2e%2fapi%2fauth%2flogin', '/documents/%252e%252e/download',
    '/documents/' + ID + '%2fdownload', '/documents/%30' + ID.slice(1) + '/download',
    '/documents/' + ID + '/download?token=secret', '/documents/' + ID + '/retry/extra',
    '/%64ocuments', '//documents', '/documents\\' + ID + '\\download'];
  for (const path of denied) assert.equal((await request(env.port, { path })).status, 404, path);
  for (const [method, path] of [['POST', '/me'], ['DELETE', '/documents'], ['PUT', '/documents'],
    ['GET', `/documents/${ID}`], ['DELETE', `/documents/${ID}/download`], ['GET', `/documents/${ID}/retry`],
    ['HEAD', '/documents'], ['OPTIONS', '/documents']]) {
    assert.equal((await request(env.port, { method, path, headers: MUTATION })).status, 405, method + path);
  }
  assert.equal(env.calls.length, permitted.length);
});

test('mutations require one configured Origin and exact X-TTD-Client; spoofed forwarded headers do not help', async (t) => {
  const env = await start(t, echo);
  const rejected = [{}, { 'x-ttd-client': 'library' }, { origin: ORIGIN },
    { origin: ORIGIN, 'x-ttd-client': 'other' }, { origin: 'http://localhost:3081', 'x-ttd-client': 'library' },
    { origin: 'https://evil.example', 'x-ttd-client': 'library' }, { origin: 'null', 'x-ttd-client': 'library' },
    { origin: ORIGIN + '/path', 'x-ttd-client': 'library' }, { origin: ORIGIN + '/..', 'x-ttd-client': 'library' },
    { origin: ORIGIN + '?query', 'x-ttd-client': 'library' }, { origin: ORIGIN + '#fragment', 'x-ttd-client': 'library' },
    { origin: 'http://user@localhost:3080', 'x-ttd-client': 'library' },
    { origin: 'http://localhost:invalid', 'x-ttd-client': 'library' },
    { origin: ORIGIN + '\\', 'x-ttd-client': 'library' },
    { origin: [ORIGIN, ORIGIN], 'x-ttd-client': 'library' },
    { origin: ORIGIN, 'x-ttd-client': ['library', 'library'] }];
  for (const headers of rejected) {
    const response = await request(env.port, { method: 'POST', path: '/documents', headers: {
      ...headers, 'x-forwarded-host': 'localhost:3080', 'x-forwarded-proto': 'http' } });
    assert.equal(response.status, 403, JSON.stringify(headers));
  }
  assert.equal(env.calls.length, 0);
  assert.equal((await request(env.port, { method: 'DELETE', path: `/documents/${ID}`, headers: MUTATION })).status, 200);
  assert.equal(env.calls[0].headers.origin, ORIGIN);
  assert.equal(env.calls[0].headers['x-ttd-client'], 'library');
  assert.equal(env.calls[0].headers['x-forwarded-host'], undefined);
});

test('GET rejects an explicit foreign Origin but allows normal same-origin browser GET without Origin', async (t) => {
  const env = await start(t, echo);
  assert.equal((await request(env.port, { headers: { origin: 'https://evil.example' } })).status, 403);
  assert.equal((await request(env.port, { headers: { origin: [ORIGIN, ORIGIN] } })).status, 403);
  assert.equal((await request(env.port)).status, 200);
  assert.equal((await request(env.port, { headers: { origin: ORIGIN } })).status, 200);
  assert.equal(env.calls.length, 2);
  assert.equal(env.calls[0].headers.origin, undefined);
  assert.equal(env.calls[0].headers['x-ttd-client'], undefined, 'bridge must not manufacture CSRF trust');
});

test('declared Content-Length ceilings reject both upload and ordinary routes before upstream connection', async (t) => {
  const env = await start(t, echo);
  for (const [path, length] of [['/documents', 105 * 1024 * 1024 + 1],
    [`/documents/${ID}/retry`, 128 * 1024 + 1], ['/me', 128 * 1024 + 1], ['/documents', '9007199254740992']]) {
    const response = await request(env.port, { path, method: path === '/me' ? 'GET' : 'POST',
      headers: { ...MUTATION, 'content-length': String(length) } });
    assert.equal(response.status, 413);
  }
  assert.equal(env.calls.length, 0);
});

test('native HTTP parser and bridge reject malformed/duplicate framing safely', async (t) => {
  const env = await start(t, echo);
  // Beyond uint64 is rejected by Node's parser before middleware (400). A
  // uint64 value beyond JS's safe-integer range reaches the bridge (413 above).
  for (const length of ['-1', 'not-a-number', '99999999999999999999', ['1', '1']]) {
    const response = await request(env.port, { method: 'POST', path: '/documents', headers: { ...MUTATION, 'content-length': length } });
    assert.equal(response.status, 400);
  }
  const typeResponse = await request(env.port, { method: 'POST', path: '/documents',
    headers: { ...MUTATION, 'content-type': ['text/plain', 'application/json'] } });
  assert.equal(typeResponse.status, 400);
  assert.equal(env.calls.length, 0);
});

test('chunked non-upload bodies accept the exact 128 KiB boundary and reject one byte more', async (t) => {
  const env = await start(t, echo);
  const path = `/documents/${ID}/retry`;
  assert.equal((await request(env.port, { path, method: 'POST', headers: MUTATION,
    chunks: [Buffer.alloc(128 * 1024)] })).status, 200);
  assert.equal(env.calls[0].bytes, 128 * 1024);
  assert.equal((await request(env.port, { path, method: 'POST', headers: MUTATION,
    chunks: [Buffer.alloc(128 * 1024), Buffer.alloc(1)] })).status, 413);
});

test('chunked uploads cannot bypass the real 105 MiB ceiling; no giant body is buffered in the stub', { timeout: 15_000 }, async (t) => {
  const env = await start(t, async (req, res, observation) => {
    Object.assign(observation, await readBody(req, false));
    if (observation.complete) { res.writeHead(200); res.end('ok'); }
  }, { timeoutMs: 3_000, maxDurationMs: 10_000 });
  const megabyte = Buffer.alloc(1024 * 1024, 0x61);
  function* chunks() { for (let n = 0; n < 106; n++) yield megabyte; }
  const response = await request(env.port, { method: 'POST', path: '/documents', headers: MUTATION,
    chunks: chunks(), deadlineMs: 12_000 });
  assert.equal(response.status, 413);
  assert.equal(env.calls.length, 1);
  assert.equal(env.calls[0].headers['content-length'], undefined);
});

test('connection failure is a fixed safe 502 with no URL, secret or raw error text', async (t) => {
  const env = await start(t, echo);
  // Closing the actual listener deterministically creates ECONNREFUSED without
  // guessing an unused port or relying on an external network service.
  await new Promise((resolve) => env.backend.close(resolve));
  const response = await request(env.port);
  assertSafe502(response);
  assert.doesNotMatch(response.body.toString(), /ECONNREFUSED|127\.0\.0\.1|native-access-token/);
});

test('socket inactivity timeout returns safe 502 and closes its stalled backend socket', async (t) => {
  const env = await start(t, async (req, res, call) => { Object.assign(call, await readBody(req)); },
    { timeoutMs: 40, maxDurationMs: 1_000 });
  assertSafe502(await request(env.port));
  assert.equal(env.calls.length, 1);
});

test('absolute deadline also bounds an active trickling upstream', async (t) => {
  const env = await start(t, async (req, res, call) => {
    Object.assign(call, await readBody(req));
    // Informational responses keep the socket active without exposing a final
    // response body. This exercises wall-clock protection, not inactivity.
    const interval = setInterval(() => { if (!res.destroyed) res.writeProcessing(); }, 10);
    res.once('close', () => clearInterval(interval));
  }, { timeoutMs: 500, maxDurationMs: 70 });
  assertSafe502(await request(env.port));
});

test('redirects and infrastructure statuses discard upstream body and secret response headers', async (t) => {
  for (const status of [301, 302, 307, 500, 503]) {
    const env = await start(t, async (req, res, call) => {
      Object.assign(call, await readBody(req));
      res.writeHead(status, { 'content-type': 'text/html', 'content-length': '31',
        'set-cookie': 'PRIVATE_COOKIE=secret', location: 'http://PRIVATE_INTERNAL_URL',
        'x-secret': 'PRIVATE_SERVICE_KEY', 'access-control-allow-origin': '*' });
      res.end('PRIVATE_STACK_AND_TOKEN_CONTENT');
    });
    const response = await request(env.port);
    assertSafe502(response);
    assert.doesNotMatch(response.body.toString(), /PRIVATE_|<html/);
    assert.equal(env.calls.length, 1, 'redirects must never be followed');
  }
});

test('normal backend client errors retain useful API status and body, not sensitive headers', async (t) => {
  for (const status of [400, 403, 404, 409, 413, 422, 429]) {
    const env = await start(t, async (req, res, call) => {
      Object.assign(call, await readBody(req));
      res.writeHead(status, { 'content-type': 'application/json', 'set-cookie': 'secret=PRIVATE',
        'x-secret': 'PRIVATE', 'content-security-policy': 'PRIVATE', 'x-frame-options': 'DENY' });
      res.end('{"detail":"Erro de validação documental."}');
    });
    const response = await request(env.port);
    assert.equal(response.status, status);
    assert.equal(json(response).detail, 'Erro de validação documental.');
    assert.equal(response.headers['set-cookie'], undefined);
    assert.equal(response.headers['x-secret'], undefined);
    assert.equal(response.headers['content-security-policy'], undefined);
    assert.equal(response.headers['x-frame-options'], undefined);
  }
});

test('binary downloads preserve attachment/type/length bytes but not cookies or backend CSP', async (t) => {
  const binary = Buffer.from([0x00, 0xff, 0x80, 0x25, 0x50, 0x44, 0x46, 0x0d, 0x0a]);
  const disposition = "attachment; filename*=utf-8''relat%C3%B3rio.pdf";
  const env = await start(t, async (req, res, call) => {
    Object.assign(call, await readBody(req));
    res.writeHead(200, { 'content-type': 'application/octet-stream', 'content-length': String(binary.length),
      'content-disposition': disposition, 'cache-control': 'no-store',
      'set-cookie': 'PRIVATE_COOKIE=secret', 'x-secret': 'PRIVATE',
      'content-security-policy': "frame-ancestors 'none'", 'x-frame-options': 'DENY',
      'access-control-allow-origin': '*' });
    res.end(binary);
  });
  const response = await request(env.port, { path: `/documents/${ID}/download` });
  assert.equal(response.status, 200);
  assert.deepEqual(response.body, binary);
  assert.equal(response.headers['content-type'], 'application/octet-stream');
  assert.equal(response.headers['content-disposition'], disposition);
  assert.equal(response.headers['content-length'], String(binary.length));
  assert.equal(response.headers['cache-control'], 'no-store');
  for (const name of ['set-cookie', 'x-secret', 'content-security-policy', 'x-frame-options', 'access-control-allow-origin']) {
    assert.equal(response.headers[name], undefined);
  }
});

test('broken download before headers becomes safe 502; partial download is aborted instead of faked JSON', async (t) => {
  const before = await start(t, async (req, res, call) => {
    Object.assign(call, await readBody(req));
    res.destroy();
  });
  assertSafe502(await request(before.port, { path: `/documents/${ID}/download` }));
  const partial = await start(t, async (req, res, call) => {
    Object.assign(call, await readBody(req));
    res.writeHead(200, { 'content-type': 'application/octet-stream', 'content-length': '100000' });
    res.write(Buffer.from('first binary bytes'));
    const timer = setTimeout(() => res.destroy(), 20);
    res.once('close', () => clearTimeout(timer));
  });
  await assert.rejects(request(partial.port, { path: `/documents/${ID}/download` }), /aborted|reset|closed/i);
});

test('early upstream rejection of an incomplete request does not hang upload/error callbacks', async (t) => {
  const env = await start(t, async (req, res) => {
    req.resume();
    res.writeHead(413, { 'content-type': 'application/json' });
    res.end('{"detail":"Ficheiro demasiado grande."}');
  });
  const response = await request(env.port, { method: 'POST', path: '/documents',
    headers: { ...MUTATION, 'content-length': '1000' }, body: Buffer.from('only a few bytes') });
  assert.equal(response.status, 413);
  assert.equal(json(response).detail, 'Ficheiro demasiado grande.');
});

test('invalid trusted upstream/origin/timeout configuration fails startup generically', () => {
  for (const options of [{ upstream: 'file:///etc/passwd' }, { upstream: 'http://user:secret@localhost' },
    { upstream: 'http://localhost/api' }, { upstream: 'http://localhost?key=PRIVATE' },
    { publicUrl: 'http://localhost:3080/path' }, { publicUrl: 'null' }]) {
    assert.throws(() => createProxy(options), { message: 'Invalid company-data proxy server configuration' });
  }
  for (const options of [{ timeoutMs: 0 }, { maxDurationMs: -1 }, { timeoutMs: '40' }, { timeoutMs: NaN }]) {
    assert.throws(() => createProxy(options), { message: 'Invalid proxy timeout configuration' });
  }
});

test('control-center allowlist forwards GET routes, rejects non-GET with 405, and blocks invalid paths/queries', async (t) => {
  const env = await start(t, async (req, res, call) => {
    Object.assign(call, await readBody(req));
    if (call.headers.authorization === 'Bearer non-admin-token') {
      res.writeHead(403, { 'content-type': 'application/json' });
      res.end('{"detail":"Só administradores podem aceder ao Centro de Controlo."}');
      return;
    }
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ ok: true, upstreamPath: call.url }));
  });

  const allowedPaths = [
    '/control-center',
    '/control-center/infrastructure',
    '/control-center/models',
    '/control-center/knowledge',
    '/control-center/security',
    '/control-center/audit',
    '/control-center/audit?limit=25',
  ];
  for (const p of allowedPaths) {
    const resp = await request(env.port, { path: p });
    assert.equal(resp.status, 200, p);
    assert.equal(json(resp).upstreamPath, '/api' + p);
  }

  // Preserves backend 403 for authenticated non-admin
  const forbidden = await request(env.port, {
    path: '/control-center',
    headers: { authorization: 'Bearer non-admin-token' },
  });
  assert.equal(forbidden.status, 403);

  // Rejects POST/DELETE on control-center routes with 405
  for (const method of ['POST', 'DELETE']) {
    const resp = await request(env.port, {
      method,
      path: '/control-center',
      headers: MUTATION,
    });
    assert.equal(resp.status, 405, method);
  }

  // Allows bounded audit pagination query on GET + new v2 GET/PATCH/POST/DELETE allowlist routes
  for (const validAuditPath of [
    '/control-center/audit?limit=10',
    '/control-center/audit?limit=25&offset=50',
    '/control-center/audit?offset=0&limit=100',
    '/control-center/audit?limit=10&source=security&q=trivy',
    '/control-center/ai-security',
    '/control-center/compliance',
    '/control-center/sovereignty',
    '/control-center/platform/config',
    '/control-center/export/config',
    '/control-center/export/diagnostics',
    '/control-center/security/targets',
    '/control-center/security/findings?severity=high',
    '/knowledge/health',
    '/knowledge/statistics',
    '/knowledge/entities?limit=25&domain=legal',
    '/knowledge/extraction/jobs?limit=20',
    '/document-intelligence/jobs?limit=10',
  ]) {
    const resp = await request(env.port, {
      path: validAuditPath,
      headers: { authorization: 'Bearer valid-admin-token' },
    });
    assert.equal(resp.status, 200, validAuditPath);
  }

  // Enforces CSRF + Origin on PATCH/POST mutations on v2 & v2.1 endpoints, forwarding valid mutations
  const badPatch = await request(env.port, {
    method: 'PATCH',
    path: '/control-center/platform/config',
    headers: { authorization: 'Bearer valid-admin-token', 'content-type': 'application/json' },
    body: JSON.stringify({ deployment_profile: 'mid_32gb' }),
  });
  assert.equal(badPatch.status, 403);

  const badKgPost = await request(env.port, {
    method: 'POST',
    path: '/knowledge/graphrag/search',
    headers: { authorization: 'Bearer valid-admin-token', 'content-type': 'application/json' },
    body: JSON.stringify({ query: 'RGPD' }),
  });
  assert.equal(badKgPost.status, 403);

  const okPatch = await request(env.port, {
    method: 'PATCH',
    path: '/control-center/platform/config',
    headers: { ...MUTATION, 'content-type': 'application/json' },
    body: JSON.stringify({ deployment_profile: 'mid_32gb' }),
  });
  assert.equal(okPatch.status, 200);

  for (const [m, p, payload] of [
    ['POST', '/knowledge/graphrag/search', { query: 'RGPD', strategy: 'AUTO' }],
    ['POST', '/knowledge/graph/traverse', { entity_id: 'ent-1', depth: 2 }],
    ['POST', '/document-intelligence/analyze', { text: 'Contrato teste' }],
    ['POST', '/document-intelligence/findings/difnd-1/decision', { decision: 'ACCEPTED' }],
    ['PATCH', '/knowledge/entities/ent-1/status', { validation_status: 'VALIDATED' }],
    ['PATCH', '/adaptive-ingestion/config', { profile: 'balanced', batch_size: 4 }],
    ['POST', '/adaptive-ingestion/pause', {}],
    ['POST', '/adaptive-ingestion/resume', {}],
    ['POST', '/adaptive-ingestion/benchmark', {}],
  ]) {
    const ok = await request(env.port, {
      method: m,
      path: p,
      headers: { ...MUTATION, 'content-type': 'application/json' },
      body: JSON.stringify(payload),
    });
    assert.equal(ok.status, 200, `${m} ${p}`);
  }

  for (const getPath of [
    '/adaptive-ingestion/status',
    '/adaptive-ingestion/config',
    '/adaptive-ingestion/jobs?limit=10',
    '/adaptive-ingestion/units/doc1-v1-u0001',
  ]) {
    const okGet = await request(env.port, { method: 'GET', path: getPath });
    assert.equal(okGet.status, 200, `GET ${getPath}`);
  }

  // Rejects disallowed paths / queries / traversal with 404 before backend
  const before = env.calls.length;
  for (const badPath of [
    '/control-center/exec',
    '/control-center/../documents',
    '/control-center/audit?limit=0',
    '/control-center/audit?limit=999',
    '/control-center/audit?offset=-1',
    '/control-center/audit?offset=100001',
    '/control-center/audit?limit=10&extra=1',
    '/control-center/security/ingest/unknown_sensor',
    '/knowledge/exec',
    '/knowledge/../secrets',
    '/knowledge/entities/bad$id/status',
    '/adaptive-ingestion/exec',
    '/adaptive-ingestion/jobs?limit=999',
  ]) {
    const resp = await request(env.port, { path: badPath });
    assert.equal(resp.status, 404, badPath);
  }
  assert.equal(env.calls.length, before);
});

test('accepts matching-port loopback alias (127.0.0.1 <-> localhost) and rejects wrong port', async (t) => {
  const env = await start(t, echo);
  const okAlias = await request(env.port, {
    method: 'POST',
    path: '/knowledge/graphrag/search',
    headers: { origin: 'http://127.0.0.1:3080', 'x-ttd-client': 'library', 'content-type': 'application/json' },
    body: JSON.stringify({ query: 'RGPD' }),
  });
  assert.equal(okAlias.status, 200);

  const badPort = await request(env.port, {
    method: 'POST',
    path: '/knowledge/graphrag/search',
    headers: { origin: 'http://127.0.0.1:3081', 'x-ttd-client': 'library', 'content-type': 'application/json' },
    body: JSON.stringify({ query: 'RGPD' }),
  });
  assert.equal(badPort.status, 403);
});

test('v2.1.4 document editing, versioning, PDF, redline and client template routes are allowlisted cleanly', async (t) => {
  const env = await start(t, echo);
  const allowed = [
    ['POST', '/documents/export-pdf'],
    ['POST', '/documents/compare-redline-docx'],
    ['GET', `/documents/${ID}/validation-export?format=pdf`],
    ['GET', `/documents/${ID}/validation-export?format=redline_docx`],
    ['GET', `/documents/${ID}/content`],
    ['PUT', `/documents/${ID}/content`],
    ['GET', `/documents/${ID}/versions`],
    ['POST', `/documents/${ID}/versions/1/restore`],
    ['GET', `/documents/${ID}/placeholders`],
    ['POST', `/documents/${ID}/fill-template`],
  ];
  for (const [method, path] of allowed) {
    const resp = await request(env.port, { method, path, headers: MUTATION });
    assert.equal(resp.status, 200, `${method} ${path}`);
  }
  const wrongMethods = [
    ['DELETE', `/documents/${ID}/content`],
    ['GET', '/documents/export-pdf'],
    ['GET', '/documents/compare-redline-docx'],
    ['POST', `/documents/${ID}/versions`],
    ['GET', `/documents/${ID}/versions/1/restore`],
    ['POST', `/documents/${ID}/placeholders`],
    ['GET', `/documents/${ID}/fill-template`],
  ];
  for (const [method, path] of wrongMethods) {
    assert.equal((await request(env.port, { method, path, headers: MUTATION })).status, 405, `${method} ${path}`);
  }
  // Content write limit raised to 512 KiB while ordinary routes stay at 128 KiB
  const bigBody = Buffer.alloc(256 * 1024, 'a');
  assert.equal(
    (await request(env.port, { method: 'PUT', path: `/documents/${ID}/content`, headers: { ...MUTATION, 'content-length': String(bigBody.length) }, body: bigBody })).status,
    200,
  );
  assert.equal(
    (await request(env.port, { method: 'PUT', path: `/documents/${ID}/content`, headers: { ...MUTATION, 'content-length': String(512 * 1024 + 1) } })).status,
    413,
  );
});
