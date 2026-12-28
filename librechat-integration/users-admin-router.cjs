'use strict';

/**
 * Native LibreChat Users & Access router mounted under /api/company-data/users*.
 * Uses LibreChat's own MongoDB `users` collection and /api/user verification —
 * never creates a second authentication system or returns password/token fields.
 */
const http = require('node:http');

const OBJECT_ID_RE = /^[a-fA-F0-9]{24}$/;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const BEARER_RE = /^Bearer ([A-Za-z0-9._~+/-]+=*)$/i;
const VALID_ROLES = new Set(['USER', 'ADMIN']);

function jsonRes(res, status, payload) {
  res.statusCode = status;
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.setHeader('Cache-Control', 'no-store');
  res.end(JSON.stringify(payload));
}

function readJsonBody(req, maxBytes = 64 * 1024) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let total = 0;
    req.on('data', (chunk) => {
      total += chunk.length;
      if (total > maxBytes) {
        reject(Object.assign(new Error('Payload demasiado grande.'), { status: 413 }));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      if (total === 0) return resolve({});
      try {
        const parsed = JSON.parse(Buffer.concat(chunks).toString('utf8'));
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          return reject(Object.assign(new Error('JSON inválido.'), { status: 400 }));
        }
        resolve(parsed);
      } catch (_) {
        reject(Object.assign(new Error('JSON inválido.'), { status: 400 }));
      }
    });
    req.on('error', () => reject(Object.assign(new Error('Erro ao ler pedido.'), { status: 400 })));
  });
}

function sanitizeUser(doc) {
  return {
    id: String(doc._id),
    name: String(doc.name || doc.username || doc.email || 'Utilizador'),
    username: String(doc.username || ''),
    email: String(doc.email || ''),
    role: String(doc.role || 'USER').toUpperCase(),
    provider: String(doc.provider || 'local'),
    created_at: doc.createdAt instanceof Date ? doc.createdAt.toISOString() : String(doc.createdAt || ''),
  };
}

function defaultVerifyToken(authorization) {
  const port = Number(process.env.PORT || 3080);
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        hostname: '127.0.0.1',
        port,
        path: '/api/user',
        method: 'GET',
        headers: { authorization },
        timeout: 8000,
      },
      (resp) => {
        const chunks = [];
        resp.on('data', (c) => chunks.push(c));
        resp.on('end', () => {
          if (resp.statusCode === 401 || resp.statusCode === 403) {
            return resolve(null);
          }
          if (resp.statusCode !== 200) {
            return reject(Object.assign(new Error('Falha ao validar sessão.'), { status: 502 }));
          }
          try {
            const parsed = JSON.parse(Buffer.concat(chunks).toString('utf8'));
            resolve(parsed && parsed.user ? parsed.user : parsed);
          } catch (_) {
            reject(Object.assign(new Error('Resposta de autenticação inválida.'), { status: 502 }));
          }
        });
      },
    );
    req.on('timeout', () => {
      req.destroy();
      reject(Object.assign(new Error('Timeout na verificação de sessão.'), { status: 502 }));
    });
    req.on('error', () => reject(Object.assign(new Error('Serviço de autenticação indisponível.'), { status: 502 })));
    req.end();
  });
}

function defaultGetCollection() {
  const mongoose = require('mongoose');
  if (!mongoose.connection || mongoose.connection.readyState !== 1 || !mongoose.connection.db) {
    throw Object.assign(new Error('Base de dados de utilizadores indisponível.'), { status: 503 });
  }
  return {
    collection: mongoose.connection.db.collection('users'),
    toObjectId: (hex) => new mongoose.Types.ObjectId(hex),
  };
}

function createUsersAdminRouter(options = {}) {
  const verifyToken = options.verifyToken || defaultVerifyToken;
  const getCollection = options.getCollection || defaultGetCollection;
  const getBcrypt = options.getBcrypt || (() => require('bcryptjs'));

  async function ensureFirstAdmin(collection) {
    const total = await collection.countDocuments({});
    if (total === 0) return null;
    const adminCount = await collection.countDocuments({ role: 'ADMIN' });
    if (adminCount > 0) return null;
    const earliest = await collection.find({}).sort({ createdAt: 1, _id: 1 }).limit(1).toArray();
    if (!earliest.length) return null;
    const target = earliest[0];
    await collection.updateOne({ _id: target._id }, { $set: { role: 'ADMIN', updatedAt: new Date() } });
    return String(target._id);
  }

  return async function handleUsersAdminRequest(req, res) {
    try {
      const authHeader = req.headers.authorization;
      if (typeof authHeader !== 'string' || !BEARER_RE.test(authHeader.trim())) {
        return jsonRes(res, 401, { detail: 'Inicie sessão no LibreChat para continuar.' });
      }
      const caller = await verifyToken(authHeader.trim());
      const callerId = caller && String(caller._id || caller.id || '');
      if (!caller || !OBJECT_ID_RE.test(callerId)) {
        return jsonRes(res, 401, { detail: 'Sessão expirada. Inicie sessão novamente.' });
      }

      const { collection, toObjectId } = getCollection();
      await ensureFirstAdmin(collection);

      const callerDoc = await collection.findOne(
        { _id: toObjectId(callerId) },
        { projection: { role: 1 } },
      );
      const effectiveRole = String(
        (callerDoc && callerDoc.role) || caller.role || 'USER',
      ).toUpperCase();
      if (effectiveRole !== 'ADMIN') {
        return jsonRes(res, 403, { detail: 'Apenas administradores podem gerir utilizadores.' });
      }

      const pathOnly = String(req.url || '').split('?')[0];

      // GET /users
      if (req.method === 'GET' && pathOnly === '/users') {
        const docs = await collection
          .find(
            {},
            { projection: { name: 1, username: 1, email: 1, role: 1, provider: 1, createdAt: 1 } },
          )
          .sort({ createdAt: 1, _id: 1 })
          .toArray();
        const users = docs.map(sanitizeUser);
        return jsonRes(res, 200, {
          users,
          total: users.length,
          admin_count: users.filter((u) => u.role === 'ADMIN').length,
          current_user_id: callerId,
        });
      }

      // POST /users
      if (req.method === 'POST' && pathOnly === '/users') {
        const body = await readJsonBody(req);
        const name = String(body.name || '').trim();
        const email = String(body.email || '').trim().toLowerCase();
        const password = String(body.password || '');
        const role = String(body.role || 'USER').trim().toUpperCase();
        if (name.length < 2 || name.length > 120) {
          return jsonRes(res, 400, { detail: 'O nome deve ter entre 2 e 120 caracteres.' });
        }
        if (!EMAIL_RE.test(email) || email.length > 254) {
          return jsonRes(res, 400, { detail: 'Endereço de email inválido.' });
        }
        if (password.length < 8 || password.length > 128) {
          return jsonRes(res, 400, { detail: 'A palavra-passe deve ter entre 8 e 128 caracteres.' });
        }
        if (!VALID_ROLES.has(role)) {
          return jsonRes(res, 400, { detail: 'Perfil inválido. Utilize USER ou ADMIN.' });
        }
        const existing = await collection.findOne({ email }, { projection: { _id: 1 } });
        if (existing) {
          return jsonRes(res, 409, { detail: 'Já existe um utilizador registado com este email.' });
        }

        const bcrypt = getBcrypt();
        const passwordHash = await bcrypt.hash(password, 10);
        const now = new Date();
        const insertDoc = {
          name,
          username: email,
          email,
          emailVerified: true,
          password: passwordHash,
          provider: 'local',
          role,
          plugins: [],
          twoFactorEnabled: false,
          termsAccepted: true,
          createdAt: now,
          updatedAt: now,
        };
        const result = await collection.insertOne(insertDoc);
        const created = sanitizeUser({ ...insertDoc, _id: result.insertedId });
        return jsonRes(res, 201, { user: created });
      }

      // PATCH /users/:id/role
      const roleMatch = pathOnly.match(/^\/users\/([a-fA-F0-9]{24})\/role$/);
      if (req.method === 'PATCH' && roleMatch) {
        const targetId = roleMatch[1];
        const body = await readJsonBody(req);
        const nextRole = String(body.role || '').trim().toUpperCase();
        if (!VALID_ROLES.has(nextRole)) {
          return jsonRes(res, 400, { detail: 'Perfil inválido. Utilize USER ou ADMIN.' });
        }
        const targetObjId = toObjectId(targetId);
        const target = await collection.findOne({ _id: targetObjId });
        if (!target) {
          return jsonRes(res, 404, { detail: 'Utilizador não encontrado.' });
        }
        if (String(target.role || '').toUpperCase() === 'ADMIN' && nextRole !== 'ADMIN') {
          const adminCount = await collection.countDocuments({ role: 'ADMIN' });
          if (adminCount <= 1) {
            return jsonRes(res, 409, { detail: 'Não é possível remover o último administrador da plataforma.' });
          }
        }
        await collection.updateOne({ _id: targetObjId }, { $set: { role: nextRole, updatedAt: new Date() } });
        return jsonRes(res, 200, { user: sanitizeUser({ ...target, role: nextRole }) });
      }

      // DELETE /users/:id
      const delMatch = pathOnly.match(/^\/users\/([a-fA-F0-9]{24})$/);
      if (req.method === 'DELETE' && delMatch) {
        const targetId = delMatch[1];
        if (targetId === callerId) {
          return jsonRes(res, 409, { detail: 'Não pode eliminar a sua própria conta ativa.' });
        }
        const targetObjId = toObjectId(targetId);
        const target = await collection.findOne({ _id: targetObjId });
        if (!target) {
          return jsonRes(res, 404, { detail: 'Utilizador não encontrado.' });
        }
        if (String(target.role || '').toUpperCase() === 'ADMIN') {
          const adminCount = await collection.countDocuments({ role: 'ADMIN' });
          if (adminCount <= 1) {
            return jsonRes(res, 409, { detail: 'Não é possível eliminar o último administrador da plataforma.' });
          }
        }
        await collection.deleteOne({ _id: targetObjId });
        return jsonRes(res, 200, { ok: true, id: targetId });
      }

      return jsonRes(res, 404, { detail: 'Rota de utilizadores não encontrada.' });
    } catch (err) {
      const status = Number.isInteger(err && err.status) ? err.status : 500;
      const detail = status < 500 && err && err.message ? err.message : 'Erro interno na gestão de utilizadores.';
      return jsonRes(res, status, { detail });
    }
  };
}

module.exports = {
  createUsersAdminRouter,
};
