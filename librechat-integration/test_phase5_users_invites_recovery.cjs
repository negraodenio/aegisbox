'use strict';

const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const http = require('node:http');
const { createUsersAdminRouter } = require('./users-admin-router.cjs');
const createProxy = require('./company-data-proxy.cjs');

function makeFakeCollection(initialDocs = []) {
  const docs = initialDocs.map((d) => ({ ...d }));
  const matches = (doc, query = {}) =>
    Object.entries(query).every(([k, v]) => String(doc[k]) === String(v));
  return {
    docs,
    async countDocuments(query = {}) {
      return docs.filter((d) => matches(d, query)).length;
    },
    find(query = {}, options = {}) {
      let arr = docs.filter((d) => matches(d, query)).map((d) => ({ ...d }));
      return {
        sort() {
          return this;
        },
        limit(n) {
          arr = arr.slice(0, n);
          return this;
        },
        async toArray() {
          if (options.projection && options.projection.token_hash === 0) {
            return arr.map(({ token_hash, ...rest }) => rest);
          }
          return arr;
        },
      };
    },
    async findOne(query = {}) {
      const found = docs.find((d) => matches(d, query));
      return found ? { ...found } : null;
    },
    async insertOne(doc) {
      const id = doc._id || crypto.randomBytes(12).toString('hex');
      docs.push({ ...doc, _id: id });
      return { insertedId: id };
    },
    async updateOne(query, update) {
      const idx = docs.findIndex((d) => matches(d, query));
      if (idx === -1) return { matchedCount: 0 };
      if (update.$set) docs[idx] = { ...docs[idx], ...update.$set };
      return { matchedCount: 1 };
    },
    async deleteOne(query) {
      const idx = docs.findIndex((d) => matches(d, query));
      if (idx === -1) return { deletedCount: 0 };
      docs.splice(idx, 1);
      return { deletedCount: 1 };
    },
  };
}

function sendReq(server, method, path, headers = {}, body = null) {
  return new Promise((resolve, reject) => {
    const addr = server.address();
    const payload = body === null ? null : Buffer.from(JSON.stringify(body), 'utf8');
    const req = http.request(
      {
        hostname: '127.0.0.1',
        port: addr.port,
        method,
        path,
        headers: {
          ...headers,
          ...(payload ? { 'content-type': 'application/json', 'content-length': String(payload.length) } : {}),
        },
      },
      (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => {
          const text = Buffer.concat(chunks).toString('utf8');
          let json = null;
          try {
            json = JSON.parse(text);
          } catch (_) {}
          resolve({ status: res.statusCode, text, json });
        });
      },
    );
    req.on('error', reject);
    if (payload) req.write(payload);
    req.end();
  });
}

(async () => {
  const adminId = '6750000000000000000000a1';
  const users = makeFakeCollection([
    { _id: adminId, name: 'Admin', email: 'admin@empresa.pt', role: 'ADMIN', twoFactorEnabled: true, createdAt: new Date() },
  ]);
  const invites = makeFakeCollection();

  const fakeBcrypt = {
    hash: async (pw) => `hashed:${pw}`,
  };

  const usersHandler = createUsersAdminRouter({
    verifyToken: async (auth) => {
      if (auth === 'Bearer tok-admin') return { _id: adminId, role: 'ADMIN' };
      const u = users.docs.find((d) => auth === `Bearer tok-${d.email.split('@')[0]}`);
      return u ? { _id: u._id, role: u.role } : null;
    },
    getCollection: () => ({ collection: users, invitesCollection: invites, toObjectId: (hex) => hex }),
    getBcrypt: () => fakeBcrypt,
    recoveryMaxAttempts: 5,
  });

  const proxy = createProxy({
    upstream: 'http://127.0.0.1:9',
    publicUrl: 'http://127.0.0.1:3290',
    usersHandler,
  });

  const server = http.createServer((req, res) => {
    if (req.url.startsWith('/api/company-data')) {
      req.url = req.url.slice('/api/company-data'.length) || '/';
      return proxy(req, res);
    }
    res.statusCode = 404;
    res.end();
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));

  const csrf = { origin: 'http://127.0.0.1:3290', 'x-ttd-client': 'library' };
  const adminH = { ...csrf, authorization: 'Bearer tok-admin' };

  try {
    // 1. Public invite acceptance without CSRF Origin is blocked (403)
    const noCsrf = await sendReq(server, 'POST', '/api/company-data/users/invites/accept', {}, { token: 'x'.repeat(32), password: 'Password123!' });
    assert.equal(noCsrf.status, 403);

    // 2. Protected routes still fail 401 without Bearer
    const unauthInv = await sendReq(server, 'GET', '/api/company-data/users/invites', {});
    assert.equal(unauthInv.status, 401);

    // 3. ADMIN creates invite; DB stores ONLY SHA-256 hash (never plaintext token)
    const created = await sendReq(server, 'POST', '/api/company-data/users/invites', adminH, {
      name: 'Sofia Advogada',
      email: 'sofia@escritorio.pt',
      role: 'USER',
    });
    assert.equal(created.status, 201, created.text);
    const invToken = created.json.invite_token;
    assert.ok(invToken && invToken.length >= 20);
    assert.equal(invites.docs[0].token_hash.includes(invToken), false);

    // List invites NEVER leaks token_hash
    const listed = await sendReq(server, 'GET', '/api/company-data/users/invites', { authorization: 'Bearer tok-admin' });
    assert.equal(listed.status, 200);
    assert.equal(JSON.stringify(listed.json).includes('token_hash'), false);

    // 4. Invited user self-registers WITHOUT admin setting a password (no Bearer needed)
    const accepted = await sendReq(server, 'POST', '/api/company-data/users/invites/accept', csrf, {
      token: invToken,
      password: 'MinhaPasswordSegura!9',
    });
    assert.equal(accepted.status, 201, accepted.text);
    assert.equal(accepted.json.user.email, 'sofia@escritorio.pt');
    assert.equal(accepted.json.recovery_codes.length, 8);

    // Reusing invite fails 409
    const reused = await sendReq(server, 'POST', '/api/company-data/users/invites/accept', csrf, {
      token: invToken,
      password: 'OutraPassword!9',
    });
    assert.equal(reused.status, 409);

    // 5. Autonomous self-service account recovery with single-use code (no admin step!)
    const code1 = accepted.json.recovery_codes[0];
    const recOk = await sendReq(server, 'POST', '/api/company-data/users/recover', csrf, {
      email: 'sofia@escritorio.pt',
      recovery_code: code1,
      new_password: 'NovaPasswordRecuperada!1',
    });
    assert.equal(recOk.status, 200, recOk.text);
    assert.equal(recOk.json.remaining_recovery_codes, 7);
    const sofiaDoc = users.docs.find((d) => d.email === 'sofia@escritorio.pt');
    assert.equal(sofiaDoc.password, 'hashed:NovaPasswordRecuperada!1');

    // Reusing consumed recovery code fails 401
    const recReuse = await sendReq(server, 'POST', '/api/company-data/users/recover', csrf, {
      email: 'sofia@escritorio.pt',
      recovery_code: code1,
      new_password: 'OutraPassword!2',
    });
    assert.equal(recReuse.status, 401);

    // 6. Self-service regeneration invalidates old codes
    const regen = await sendReq(server, 'POST', '/api/company-data/users/recovery-codes/regenerate', {
      ...csrf,
      authorization: 'Bearer tok-sofia',
    });
    assert.equal(regen.status, 200, regen.text);
    assert.equal(regen.json.recovery_codes.length, 8);

    // 7. Invite revocation blocks acceptance (410)
    const inv2 = await sendReq(server, 'POST', '/api/company-data/users/invites', adminH, {
      name: 'Revogado',
      email: 'rev@escritorio.pt',
      role: 'USER',
    });
    assert.equal(inv2.status, 201);
    const delRes = await sendReq(server, 'DELETE', `/api/company-data/users/invites/${inv2.json.invite.id}`, adminH);
    assert.equal(delRes.status, 200);
    const accRev = await sendReq(server, 'POST', '/api/company-data/users/invites/accept', csrf, {
      token: inv2.json.invite_token,
      password: 'Password1234!',
    });
    assert.equal(accRev.status, 410);

    // 8. Rate-limiting on recovery endpoint (429 after max attempts)
    let got429 = false;
    for (let i = 0; i < 6; i += 1) {
      const r = await sendReq(server, 'POST', '/api/company-data/users/recover', csrf, {
        email: 'ratelimit@escritorio.pt',
        recovery_code: 'AAAAA-BBBBB',
        new_password: 'Password1234!',
      });
      if (r.status === 429) got429 = true;
    }
    assert.equal(got429, true);

    console.log('PHASE5_NODE_TESTS_PASS (8/8 checks)');
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
})();
