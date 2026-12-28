'use strict';

const assert = require('node:assert/strict');
const { once } = require('node:events');
const http = require('node:http');
const { test } = require('node:test');
const { createUsersAdminRouter } = require('../../librechat-integration/users-admin-router.cjs');

function makeMemoryCollection(initialDocs = []) {
  let seq = 100;
  const docs = initialDocs.map((d) => ({ ...d }));

  const matches = (doc, query = {}) => {
    for (const [k, v] of Object.entries(query)) {
      if (String(doc[k]) !== String(v)) return false;
    }
    return true;
  };

  const applyProjection = (doc, projection) => {
    if (!projection) return { ...doc };
    const out = { _id: doc._id };
    for (const [k, flag] of Object.entries(projection)) {
      if (flag && k in doc) out[k] = doc[k];
    }
    return out;
  };

  return {
    docs,
    collection: {
      async countDocuments(query = {}) {
        return docs.filter((d) => matches(d, query)).length;
      },
      find(query = {}, options = {}) {
        let items = docs.filter((d) => matches(d, query)).map((d) => applyProjection(d, options.projection));
        return {
          sort() {
            items = [...items].sort((a, b) => String(a.createdAt || '').localeCompare(String(b.createdAt || '')));
            return this;
          },
          limit(n) {
            items = items.slice(0, n);
            return this;
          },
          async toArray() {
            return items;
          },
        };
      },
      async findOne(query = {}, options = {}) {
        const hit = docs.find((d) => matches(d, query));
        return hit ? applyProjection(hit, options.projection) : null;
      },
      async insertOne(doc) {
        seq += 1;
        const _id = String(seq).padStart(24, 'a');
        docs.push({ ...doc, _id });
        return { insertedId: _id };
      },
      async updateOne(query, update) {
        const hit = docs.find((d) => matches(d, query));
        if (hit && update && update.$set) Object.assign(hit, update.$set);
        return { matchedCount: hit ? 1 : 0 };
      },
      async deleteOne(query) {
        const idx = docs.findIndex((d) => matches(d, query));
        if (idx >= 0) docs.splice(idx, 1);
        return { deletedCount: idx >= 0 ? 1 : 0 };
      },
    },
    toObjectId: (hex) => hex,
  };
}

async function callJson(server, method, path, headers = {}, bodyObj) {
  const addr = server.address();
  const payload = bodyObj === undefined ? null : JSON.stringify(bodyObj);
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        hostname: '127.0.0.1',
        port: addr.port,
        path,
        method,
        headers: {
          ...headers,
          ...(payload !== null
            ? { 'content-type': 'application/json', 'content-length': Buffer.byteLength(payload) }
            : {}),
        },
      },
      (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => {
          const text = Buffer.concat(chunks).toString('utf8');
          resolve({ status: res.statusCode, json: text ? JSON.parse(text) : {} });
        });
      },
    );
    req.on('error', reject);
    if (payload !== null) req.write(payload);
    req.end();
  });
}

test('users-admin-router enforces 401/403, bootstraps 1st admin, and prevents removing last admin or self', async () => {
  const id1 = '6b19bfb8347413503965817a';
  const id2 = '6b19be969498dc48687cb7f3';
  const db = makeMemoryCollection([
    {
      _id: id1,
      name: 'Denio',
      username: 'negraodenio@gmail.com',
      email: 'negraodenio@gmail.com',
      role: 'USER',
      password: 'SECRET_BCRYPT_HASH_MUST_NEVER_LEAK',
      provider: 'local',
      createdAt: new Date('2026-12-01T10:00:00Z'),
    },
    {
      _id: id2,
      name: 'Colega',
      username: 'colega@escritorio.pt',
      email: 'colega@escritorio.pt',
      role: 'USER',
      password: 'ANOTHER_SECRET_HASH',
      provider: 'local',
      createdAt: new Date('2026-12-02T10:00:00Z'),
    },
  ]);

  const tokens = {
    'Bearer tok-first': { _id: id1, role: 'USER' },
    'Bearer tok-user': { _id: id2, role: 'USER' },
  };
  const handler = createUsersAdminRouter({
    verifyToken: async (auth) => tokens[auth] || null,
    getCollection: () => db,
    getBcrypt: () => ({ hash: async (pw) => 'hashed:' + pw }),
  });

  const server = http.createServer((req, res) => handler(req, res));
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');

  try {
    // 401 unauthenticated & invalid token
    assert.equal((await callJson(server, 'GET', '/users')).status, 401);
    assert.equal((await callJson(server, 'GET', '/users', { authorization: 'Bearer bad' })).status, 401);

    // 2nd user is USER -> triggers ensureFirstAdmin on id1, then rejects id2 with 403
    const denied = await callJson(server, 'GET', '/users', { authorization: 'Bearer tok-user' });
    assert.equal(denied.status, 403);
    assert.equal(db.docs[0].role, 'ADMIN'); // 1st user auto-promoted!

    // Bootstrapped 1st user lists users safely (no password leaked!)
    const list1 = await callJson(server, 'GET', '/users', { authorization: 'Bearer tok-first' });
    assert.equal(list1.status, 200);
    assert.equal(list1.json.total, 2);
    assert.equal(list1.json.admin_count, 1);
    assert.equal(JSON.stringify(list1.json).includes('SECRET_BCRYPT_HASH'), false);

    // Cannot demote or delete last admin (id1)
    const demoteLast = await callJson(server, 'PATCH', `/users/${id1}/role`, { authorization: 'Bearer tok-first' }, { role: 'USER' });
    assert.equal(demoteLast.status, 409);
    const delSelf = await callJson(server, 'DELETE', `/users/${id1}`, { authorization: 'Bearer tok-first' });
    assert.equal(delSelf.status, 409);

    // Create 3rd user & reject duplicate email
    const created = await callJson(
      server,
      'POST',
      '/users',
      { authorization: 'Bearer tok-first' },
      { name: 'Advogada Silva', email: 'silva@escritorio.pt', password: 'Password123!', role: 'USER' },
    );
    assert.equal(created.status, 201);
    assert.equal(created.json.user.role, 'USER');
    assert.equal('password' in created.json.user, false);

    const dup = await callJson(
      server,
      'POST',
      '/users',
      { authorization: 'Bearer tok-first' },
      { name: 'Duplicado', email: 'silva@escritorio.pt', password: 'Password123!' },
    );
    assert.equal(dup.status, 409);

    // Promote colleague to ADMIN, then demote back to USER, then delete
    const prom = await callJson(server, 'PATCH', `/users/${id2}/role`, { authorization: 'Bearer tok-first' }, { role: 'ADMIN' });
    assert.equal(prom.status, 200);
    assert.equal(prom.json.user.role, 'ADMIN');

    const dem = await callJson(server, 'PATCH', `/users/${id2}/role`, { authorization: 'Bearer tok-first' }, { role: 'USER' });
    assert.equal(dem.status, 200);
    assert.equal(dem.json.user.role, 'USER');

    const del = await callJson(server, 'DELETE', `/users/${created.json.user.id}`, { authorization: 'Bearer tok-first' });
    assert.equal(del.status, 200);
  } finally {
    server.close();
  }
});
