'use strict';

/**
 * Native LibreChat Users, Invites & Autonomous Recovery router mounted under
 * /api/company-data/users*.
 *
 * Uses LibreChat's own MongoDB `users` collection and /api/user verification —
 * never creates a second authentication system or returns password/token hashes.
 */
const crypto = require('node:crypto');
const http = require('node:http');

const OBJECT_ID_RE = /^[a-fA-F0-9]{24}$/;
const INVITE_ID_RE = /^inv-[a-fA-F0-9]{16}$/;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const BEARER_RE = /^Bearer ([A-Za-z0-9._~+/-]+=*)$/i;
const VALID_ROLES = new Set(['USER', 'ADMIN']);
const RECOVERY_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';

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

function sha256Hex(raw) {
  return crypto.createHash('sha256').update(String(raw || ''), 'utf8').digest('hex');
}

function timingSafeHexEqual(a, b) {
  const bufA = Buffer.from(String(a || ''), 'utf8');
  const bufB = Buffer.from(String(b || ''), 'utf8');
  if (bufA.length !== bufB.length) return false;
  return crypto.timingSafeEqual(bufA, bufB);
}

function normalizeRecoveryCode(raw) {
  return String(raw || '').replace(/[\s-]+/g, '').toUpperCase();
}

function generateRecoveryCodes(count = 8) {
  const plain = [];
  const hashes = [];
  for (let i = 0; i < count; i += 1) {
    let raw = '';
    for (let j = 0; j < 10; j += 1) {
      raw += RECOVERY_ALPHABET[crypto.randomInt(RECOVERY_ALPHABET.length)];
    }
    plain.push(`${raw.slice(0, 5)}-${raw.slice(5)}`);
    hashes.push(sha256Hex(raw));
  }
  return { plain, hashes };
}

function sanitizeUser(doc) {
  return {
    id: String(doc._id),
    name: String(doc.name || doc.username || doc.email || 'Utilizador'),
    username: String(doc.username || ''),
    email: String(doc.email || ''),
    role: String(doc.role || 'USER').toUpperCase(),
    provider: String(doc.provider || 'local'),
    two_factor_enabled: Boolean(doc.twoFactorEnabled),
    suspended: Boolean(doc.suspended),
    created_at: doc.createdAt instanceof Date ? doc.createdAt.toISOString() : String(doc.createdAt || ''),
  };
}

function sanitizeInvite(doc) {
  const nowMs = Date.now();
  const expIso = doc.expires_at instanceof Date ? doc.expires_at.toISOString() : String(doc.expires_at || '');
  let status = String(doc.status || 'pending');
  if (status === 'pending' && expIso && Date.parse(expIso) <= nowMs) {
    status = 'expired';
  }
  return {
    id: String(doc.id || doc._id),
    email: String(doc.email || ''),
    name: String(doc.name || ''),
    role: String(doc.role || 'USER').toUpperCase(),
    status,
    expires_at: expIso,
    created_by: String(doc.created_by || ''),
    created_at: doc.created_at instanceof Date ? doc.created_at.toISOString() : String(doc.created_at || ''),
    accepted_at: doc.accepted_at ? String(doc.accepted_at) : null,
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
    invitesCollection: mongoose.connection.db.collection('aegisbox_invites'),
    sessionsCollection: mongoose.connection.db.collection('sessions'),
    conversationsCollection: mongoose.connection.db.collection('conversations'),
    messagesCollection: mongoose.connection.db.collection('messages'),
    toObjectId: (hex) => new mongoose.Types.ObjectId(hex),
  };
}

function createUsersAdminRouter(options = {}) {
  const verifyToken = options.verifyToken || defaultVerifyToken;
  const getCollection = options.getCollection || defaultGetCollection;
  const getBcrypt = options.getBcrypt || (() => require('bcryptjs'));
  const recoveryWindowMs = Number(options.recoveryWindowMs || 15 * 60 * 1000);
  const recoveryMaxAttempts = Number(options.recoveryMaxAttempts || 5);
  const recoveryAttempts = new Map();

  function checkRecoveryRateLimit(key) {
    const now = Date.now();
    const bucket = (recoveryAttempts.get(key) || []).filter((ts) => now - ts < recoveryWindowMs);
    if (bucket.length >= recoveryMaxAttempts) {
      recoveryAttempts.set(key, bucket);
      return false;
    }
    bucket.push(now);
    if (recoveryAttempts.size > 2048) recoveryAttempts.clear();
    recoveryAttempts.set(key, bucket);
    return true;
  }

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
      const pathOnly = String(req.url || '').split('?')[0];

      // ── Public Self-Service Invite Acceptance (zero manual admin step) ──
      if (req.method === 'POST' && pathOnly === '/users/invites/accept') {
        const { collection, invitesCollection } = getCollection();
        if (!invitesCollection) {
          return jsonRes(res, 503, { detail: 'Serviço de convites indisponível.' });
        }
        const body = await readJsonBody(req);
        const token = String(body.token || '').trim();
        const password = String(body.password || '');
        if (!token || token.length < 16 || token.length > 256) {
          return jsonRes(res, 400, { detail: 'Token de convite inválido.' });
        }
        if (password.length < 8 || password.length > 128) {
          return jsonRes(res, 400, { detail: 'A palavra-passe deve ter entre 8 e 128 caracteres.' });
        }
        const tokenHash = sha256Hex(token);
        const invite = await invitesCollection.findOne({ token_hash: tokenHash });
        if (!invite) {
          return jsonRes(res, 404, { detail: 'Convite não encontrado ou inválido.' });
        }
        if (invite.status === 'accepted') {
          return jsonRes(res, 409, { detail: 'Este convite já foi utilizado.' });
        }
        if (invite.status === 'revoked') {
          return jsonRes(res, 410, { detail: 'Este convite foi revogado.' });
        }
        const expMs = Date.parse(String(invite.expires_at || ''));
        if (Number.isFinite(expMs) && expMs <= Date.now()) {
          return jsonRes(res, 410, { detail: 'Este convite expirou. Peça um novo convite.' });
        }
        const email = String(invite.email || '').trim().toLowerCase();
        const existing = await collection.findOne({ email }, { projection: { _id: 1 } });
        if (existing) {
          return jsonRes(res, 409, { detail: 'Já existe uma conta registada com este email.' });
        }
        const name = String(body.name || invite.name || email.split('@')[0]).trim();
        if (name.length < 2 || name.length > 120) {
          return jsonRes(res, 400, { detail: 'O nome deve ter entre 2 e 120 caracteres.' });
        }
        const role = VALID_ROLES.has(String(invite.role || '').toUpperCase())
          ? String(invite.role).toUpperCase()
          : 'USER';
        const bcrypt = getBcrypt();
        const passwordHash = await bcrypt.hash(password, 10);
        const { plain: recoveryCodes, hashes: recoveryHashes } = generateRecoveryCodes(8);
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
          aegisboxRecoveryCodeHashes: recoveryHashes,
          createdAt: now,
          updatedAt: now,
        };
        const result = await collection.insertOne(insertDoc);
        await invitesCollection.updateOne(
          { id: invite.id },
          { $set: { status: 'accepted', accepted_at: now.toISOString(), accepted_user_id: String(result.insertedId) } },
        );
        return jsonRes(res, 201, {
          ok: true,
          user: sanitizeUser({ ...insertDoc, _id: result.insertedId }),
          recovery_codes: recoveryCodes,
        });
      }

      // ── Public Self-Service Autonomous Account Recovery ──
      if (req.method === 'POST' && pathOnly === '/users/recover') {
        const body = await readJsonBody(req);
        const email = String(body.email || '').trim().toLowerCase();
        const code = normalizeRecoveryCode(body.recovery_code || '');
        const newPassword = String(body.new_password || '');
        const ip = String((req.socket && req.socket.remoteAddress) || 'local');
        if (!checkRecoveryRateLimit(`${ip}:${email}`)) {
          return jsonRes(res, 429, { detail: 'Muitas tentativas de recuperação. Aguarde alguns minutos.' });
        }
        if (!EMAIL_RE.test(email) || !code || code.length < 8) {
          return jsonRes(res, 400, { detail: 'Indique email e código de recuperação válidos.' });
        }
        if (newPassword.length < 8 || newPassword.length > 128) {
          return jsonRes(res, 400, { detail: 'A nova palavra-passe deve ter entre 8 e 128 caracteres.' });
        }
        const { collection } = getCollection();
        const userDoc = await collection.findOne({ email });
        const hashes = Array.isArray(userDoc && userDoc.aegisboxRecoveryCodeHashes)
          ? userDoc.aegisboxRecoveryCodeHashes
          : [];
        const candidateHash = sha256Hex(code);
        let matchedIdx = -1;
        for (let i = 0; i < hashes.length; i += 1) {
          if (timingSafeHexEqual(hashes[i], candidateHash)) {
            matchedIdx = i;
          }
        }
        if (!userDoc || matchedIdx === -1) {
          return jsonRes(res, 401, { detail: 'Email ou código de recuperação inválido.' });
        }
        const remaining = hashes.filter((_, idx) => idx !== matchedIdx);
        const bcrypt = getBcrypt();
        const passwordHash = await bcrypt.hash(newPassword, 10);
        await collection.updateOne(
          { _id: userDoc._id },
          {
            $set: {
              password: passwordHash,
              aegisboxRecoveryCodeHashes: remaining,
              updatedAt: new Date(),
            },
          },
        );
        return jsonRes(res, 200, { ok: true, remaining_recovery_codes: remaining.length });
      }

      // ── Authenticated routes below ──
      const authHeader = req.headers.authorization;
      if (typeof authHeader !== 'string' || !BEARER_RE.test(authHeader.trim())) {
        return jsonRes(res, 401, { detail: 'Inicie sessão no LibreChat para continuar.' });
      }
      const caller = await verifyToken(authHeader.trim());
      const callerId = caller && String(caller._id || caller.id || '');
      if (!caller || !OBJECT_ID_RE.test(callerId)) {
        return jsonRes(res, 401, { detail: 'Sessão expirada. Inicie sessão novamente.' });
      }

      const {
        collection,
        invitesCollection,
        sessionsCollection,
        conversationsCollection,
        messagesCollection,
        toObjectId,
      } = getCollection();

      // Self-service recovery code regeneration (any authenticated user)
      if (req.method === 'POST' && pathOnly === '/users/recovery-codes/regenerate') {
        const callerObjId = toObjectId(callerId);
        const existing = await collection.findOne({ _id: callerObjId }, { projection: { _id: 1 } });
        if (!existing) {
          return jsonRes(res, 404, { detail: 'Conta não encontrada.' });
        }
        const { plain, hashes } = generateRecoveryCodes(8);
        await collection.updateOne(
          { _id: callerObjId },
          { $set: { aegisboxRecoveryCodeHashes: hashes, updatedAt: new Date() } },
        );
        return jsonRes(res, 200, { ok: true, recovery_codes: plain });
      }

      // Personal conversations export (and optional purge) — allowed for self OR ADMIN during offboarding
      const convExportMatch = pathOnly.match(/^\/users\/([a-fA-F0-9]{24})\/conversations-export$/);
      if (req.method === 'POST' && convExportMatch) {
        const targetId = convExportMatch[1];
        const callerDocPre = await collection.findOne({ _id: toObjectId(callerId) }, { projection: { role: 1 } });
        const callerRolePre = String((callerDocPre && callerDocPre.role) || caller.role || 'USER').toUpperCase();
        if (targetId !== callerId && callerRolePre !== 'ADMIN') {
          return jsonRes(res, 403, { detail: 'Sem permissão para exportar conversas deste utilizador.' });
        }
        const body = await readJsonBody(req);
        const purge = Boolean(body.purge);
        const matchUser = (doc) => String(doc.user || '') === targetId;
        let convs = [];
        let msgsCount = 0;
        if (conversationsCollection) {
          const allConvs = await conversationsCollection.find({}).toArray();
          convs = allConvs.filter(matchUser);
        }
        if (messagesCollection) {
          const allMsgs = await messagesCollection.find({}).toArray();
          const userMsgs = allMsgs.filter(matchUser);
          msgsCount = userMsgs.length;
          const byConv = new Map();
          for (const m of userMsgs) {
            const cid = String(m.conversationId || '');
            if (!byConv.has(cid)) byConv.set(cid, []);
            byConv.get(cid).push({
              role: m.isCreatedByUser ? 'user' : 'assistant',
              text: String(m.text || ''),
              created_at: m.createdAt || null,
            });
          }
          convs = convs.map((c) => ({
            conversationId: String(c.conversationId || c._id || ''),
            title: String(c.title || 'Conversa'),
            created_at: c.createdAt || null,
            messages: byConv.get(String(c.conversationId || c._id || '')) || [],
          }));
        }
        let purged = false;
        if (purge) {
          if (conversationsCollection && typeof conversationsCollection.deleteMany === 'function') {
            await conversationsCollection.deleteMany({ user: targetId });
          }
          if (messagesCollection && typeof messagesCollection.deleteMany === 'function') {
            await messagesCollection.deleteMany({ user: targetId });
          }
          purged = true;
        }
        return jsonRes(res, 200, {
          ok: true,
          user_id: targetId,
          exported_at: new Date().toISOString(),
          conversations: convs,
          conversations_count: convs.length,
          messages_count: msgsCount,
          purged,
        });
      }

      // ── ADMIN-only routes below ──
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

      // GET /users/invites
      if (req.method === 'GET' && pathOnly === '/users/invites') {
        if (!invitesCollection) {
          return jsonRes(res, 503, { detail: 'Serviço de convites indisponível.' });
        }
        const docs = await invitesCollection
          .find({}, { projection: { token_hash: 0 } })
          .sort({ created_at: -1 })
          .toArray();
        return jsonRes(res, 200, { invites: docs.map(sanitizeInvite) });
      }

      // POST /users/invites
      if (req.method === 'POST' && pathOnly === '/users/invites') {
        if (!invitesCollection) {
          return jsonRes(res, 503, { detail: 'Serviço de convites indisponível.' });
        }
        const body = await readJsonBody(req);
        const name = String(body.name || '').trim();
        const email = String(body.email || '').trim().toLowerCase();
        const role = String(body.role || 'USER').trim().toUpperCase();
        const hoursRaw = Number(body.expires_in_hours || 72);
        const expiresHours = Number.isFinite(hoursRaw) ? Math.max(1, Math.min(hoursRaw, 168)) : 72;
        if (name.length < 2 || name.length > 120) {
          return jsonRes(res, 400, { detail: 'O nome deve ter entre 2 e 120 caracteres.' });
        }
        if (!EMAIL_RE.test(email) || email.length > 254) {
          return jsonRes(res, 400, { detail: 'Endereço de email inválido.' });
        }
        if (!VALID_ROLES.has(role)) {
          return jsonRes(res, 400, { detail: 'Perfil inválido. Utilize USER ou ADMIN.' });
        }
        const existingUser = await collection.findOne({ email }, { projection: { _id: 1 } });
        if (existingUser) {
          return jsonRes(res, 409, { detail: 'Já existe um utilizador registado com este email.' });
        }
        const inviteToken = crypto.randomBytes(32).toString('base64url');
        const inviteId = `inv-${crypto.randomBytes(8).toString('hex')}`;
        const now = new Date();
        const expiresAt = new Date(now.getTime() + expiresHours * 3600 * 1000);
        const doc = {
          id: inviteId,
          email,
          name,
          role,
          status: 'pending',
          token_hash: sha256Hex(inviteToken),
          created_by: callerId,
          created_at: now.toISOString(),
          expires_at: expiresAt.toISOString(),
          accepted_at: null,
        };
        await invitesCollection.insertOne(doc);
        return jsonRes(res, 201, {
          invite: sanitizeInvite(doc),
          invite_token: inviteToken,
          invite_path: `/login?invite=${encodeURIComponent(inviteToken)}`,
        });
      }

      // DELETE /users/invites/:id
      const revMatch = pathOnly.match(/^\/users\/invites\/(inv-[a-fA-F0-9]{16})$/);
      if (req.method === 'DELETE' && revMatch) {
        if (!invitesCollection) {
          return jsonRes(res, 503, { detail: 'Serviço de convites indisponível.' });
        }
        const invId = revMatch[1];
        if (!INVITE_ID_RE.test(invId)) {
          return jsonRes(res, 400, { detail: 'Identificador de convite inválido.' });
        }
        const existing = await invitesCollection.findOne({ id: invId });
        if (!existing) {
          return jsonRes(res, 404, { detail: 'Convite não encontrado.' });
        }
        await invitesCollection.updateOne({ id: invId }, { $set: { status: 'revoked', revoked_at: new Date().toISOString() } });
        return jsonRes(res, 200, { ok: true, id: invId });
      }

      // POST /users/:id/suspend — immediate account suspension + session revocation
      const susMatch = pathOnly.match(/^\/users\/([a-fA-F0-9]{24})\/suspend$/);
      if (req.method === 'POST' && susMatch) {
        const targetId = susMatch[1];
        if (targetId === callerId) {
          return jsonRes(res, 409, { detail: 'Não pode suspender a sua própria conta ativa.' });
        }
        const targetObjId = toObjectId(targetId);
        const target = await collection.findOne({ _id: targetObjId });
        if (!target) {
          return jsonRes(res, 404, { detail: 'Utilizador não encontrado.' });
        }
        if (String(target.role || '').toUpperCase() === 'ADMIN') {
          const adminCount = await collection.countDocuments({ role: 'ADMIN' });
          if (adminCount <= 1) {
            return jsonRes(res, 409, { detail: 'Não é possível suspender o último administrador da plataforma.' });
          }
        }
        const suspendedAt = new Date().toISOString();
        await collection.updateOne(
          { _id: targetObjId },
          { $set: { suspended: true, suspendedAt, suspendedBy: callerId, updatedAt: new Date() } },
        );
        let sessionsRevoked = 0;
        if (sessionsCollection && typeof sessionsCollection.deleteMany === 'function') {
          const del1 = await sessionsCollection.deleteMany({ user: targetObjId });
          const del2 = await sessionsCollection.deleteMany({ user: targetId });
          sessionsRevoked = Number((del1 && del1.deletedCount) || 0) + Number((del2 && del2.deletedCount) || 0);
        }
        return jsonRes(res, 200, {
          ok: true,
          id: targetId,
          suspended: true,
          suspended_at: suspendedAt,
          sessions_revoked: sessionsRevoked,
        });
      }

      // GET /users
      if (req.method === 'GET' && pathOnly === '/users') {
        const docs = await collection
          .find(
            {},
            {
              projection: {
                name: 1,
                username: 1,
                email: 1,
                role: 1,
                provider: 1,
                twoFactorEnabled: 1,
                createdAt: 1,
              },
            },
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
