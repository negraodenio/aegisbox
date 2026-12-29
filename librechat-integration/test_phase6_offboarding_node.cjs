'use strict';

const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const http = require('node:http');
const { createUsersAdminRouter } = require('./users-admin-router.cjs');
const createProxy = require('./company-data-proxy.cjs');

function makeCol(initial = []) {
  const docs = initial.map((d) => ({ ...d }));
  const matches = (d, q = {}) => Object.entries(q).every(([k, v]) => String(d[k]) === String(v));
  return {
    docs,
    async countDocuments(q = {}) { return docs.filter((d) => matches(d, q)).length; },
    find(q = {}) {
      const arr = docs.filter((d) => matches(d, q)).map((d) => ({ ...d }));
      return { sort() { return this; }, limit() { return this; }, async toArray() { return arr; } };
    },
    async findOne(q = {}) { const f = docs.find((d) => matches(d, q)); return f ? { ...f } : null; },
    async insertOne(doc) { const id = doc._id || crypto.randomBytes(12).toString('hex'); docs.push({ ...doc, _id: id }); return { insertedId: id }; },
    async updateOne(q, u) { const i = docs.findIndex((d) => matches(d, q)); if (i >= 0 && u.$set) docs[i] = { ...docs[i], ...u.$set }; return { matchedCount: i >= 0 ? 1 : 0 }; },
    async deleteOne(q) { const i = docs.findIndex((d) => matches(d, q)); if (i >= 0) { docs.splice(i, 1); return { deletedCount: 1 }; } return { deletedCount: 0 }; },
    async deleteMany(q) {
      let deleted = 0;
      for (let i = docs.length - 1; i >= 0; i -= 1) {
        if (matches(docs[i], q)) { docs.splice(i, 1); deleted += 1; }
      }
      return { deletedCount: deleted };
    },
  };
}

function reqJson(server, method, path, headers = {}, body = null) {
  return new Promise((resolve, reject) => {
    const payload = body === null ? null : Buffer.from(JSON.stringify(body), 'utf8');
    const req = http.request(
      {
        hostname: '127.0.0.1',
        port: server.address().port,
        method,
        path,
        headers: { ...headers, ...(payload ? { 'content-type': 'application/json', 'content-length': String(payload.length) } : {}) },
      },
      (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => {
          const text = Buffer.concat(chunks).toString('utf8');
          let json = null;
          try { json = JSON.parse(text); } catch (_) {}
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
  const empId = '6750000000000000000000b1';
  const users = makeCol([
    { _id: adminId, name: 'Admin', email: 'admin@empresa.pt', role: 'ADMIN', createdAt: new Date() },
    { _id: empId, name: 'Ana', email: 'ana@empresa.pt', role: 'USER', createdAt: new Date() },
  ]);
  const sessions = makeCol([
    { _id: 's1', user: empId, token: 'sess1' },
    { _id: 's2', user: empId, token: 'sess2' },
    { _id: 's3', user: adminId, token: 'sess-adm' },
  ]);
  const conversations = makeCol([
    { _id: 'c1', conversationId: 'conv-1', user: empId, title: 'Rascunho Ana' },
    { _id: 'c2', conversationId: 'conv-2', user: adminId, title: 'Admin Chat' },
  ]);
  const messages = makeCol([
    { _id: 'm1', conversationId: 'conv-1', user: empId, isCreatedByUser: true, text: 'Pergunta privada da Ana' },
    { _id: 'm2', conversationId: 'conv-2', user: adminId, isCreatedByUser: true, text: 'Pergunta admin' },
  ]);

  const usersHandler = createUsersAdminRouter({
    verifyToken: async (auth) => {
      if (auth === 'Bearer tok-admin') return { _id: adminId, role: 'ADMIN' };
      if (auth === 'Bearer tok-ana') return { _id: empId, role: 'USER' };
      return null;
    },
    getCollection: () => ({
      collection: users,
      invitesCollection: makeCol(),
      sessionsCollection: sessions,
      conversationsCollection: conversations,
      messagesCollection: messages,
      toObjectId: (hex) => hex,
    }),
  });

  const proxy = createProxy({ upstream: 'http://127.0.0.1:9', publicUrl: 'http://127.0.0.1:3290', usersHandler });
  const server = http.createServer((req, res) => {
    if (req.url.startsWith('/api/company-data')) {
      req.url = req.url.slice('/api/company-data'.length) || '/';
      return proxy(req, res);
    }
    res.statusCode = 404; res.end();
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));

  const csrf = { origin: 'http://127.0.0.1:3290', 'x-ttd-client': 'library' };
  const adminH = { ...csrf, authorization: 'Bearer tok-admin' };
  const anaH = { ...csrf, authorization: 'Bearer tok-ana' };

  try {
    // 1. Self-suspend blocked (409) and non-admin suspend blocked (403)
    assert.equal((await reqJson(server, 'POST', `/api/company-data/users/${adminId}/suspend`, adminH)).status, 409);
    assert.equal((await reqJson(server, 'POST', `/api/company-data/users/${empId}/suspend`, anaH)).status, 403);

    // 2. ADMIN suspends employee -> marks suspended & immediately revokes ALL employee sessions (admin untouched!)
    const sus = await reqJson(server, 'POST', `/api/company-data/users/${empId}/suspend`, adminH);
    assert.equal(sus.status, 200, sus.text);
    assert.equal(sus.json.suspended, true);
    assert.equal(sus.json.sessions_revoked, 2);
    assert.equal(sessions.docs.filter((s) => s.user === empId).length, 0);
    assert.equal(sessions.docs.filter((s) => s.user === adminId).length, 1);

    // 3. Export personal conversations in open format (admin chat untouched)
    const exp = await reqJson(server, 'POST', `/api/company-data/users/${empId}/conversations-export`, adminH, { purge: false });
    assert.equal(exp.status, 200, exp.text);
    assert.equal(exp.json.conversations_count, 1);
    assert.equal(exp.json.messages_count, 1);
    assert.equal(exp.json.conversations[0].messages[0].text, 'Pergunta privada da Ana');

    // 4. Purge personal conversations (admin chat untouched!)
    const prg = await reqJson(server, 'POST', `/api/company-data/users/${empId}/conversations-export`, adminH, { purge: true });
    assert.equal(prg.status, 200, prg.text);
    assert.equal(prg.json.purged, true);
    assert.equal(conversations.docs.filter((c) => c.user === empId).length, 0);
    assert.equal(messages.docs.filter((m) => m.user === empId).length, 0);
    assert.equal(conversations.docs.filter((c) => c.user === adminId).length, 1);

    console.log('PHASE6_NODE_OFFBOARDING_PASS (4/4 checks)');
  } finally {
    await new Promise((r) => server.close(r));
  }
})();
