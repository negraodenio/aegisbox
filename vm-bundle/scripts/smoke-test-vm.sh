#!/usr/bin/env bash
# ==============================================================================
# AegisBox Europe v2.2.0 — Smoke Test Pós-Instalação (6 itens PASS/FAIL)
#   1. Serviços UP & Healthy
#   2. Login Admin
#   3. Talk to Data + documento de exemplo + citação [1]
#   4. Geração de documento (.md + .docx OOXML válido)
#   5. Gráfico de barras renderizado (SVG determinístico / tabela recuperada)
#   6. Cofre do funcionário (isolamento A vs B e proibição de leitura pelo ADMIN)
#
# Uso:
#   ADMIN_EMAIL=admin@empresa.pt ADMIN_PASSWORD='...' bash scripts/smoke-test-vm.sh
#   (Opcional: USER_B_EMAIL=... USER_B_PASSWORD=... ou SMOKE_AUTO_REGISTER=true
#    quando ALLOW_REGISTRATION=true antes de fechar o registo.)
# ==============================================================================
set -euo pipefail

BUNDLE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
COMPOSE_FILE="${BUNDLE_DIR}/docker-compose.yml"
ENV_FILE="${BUNDLE_DIR}/.env"
PROJECT="aegisbox"
BASE_URL="${SMOKE_BASE_URL:-https://127.0.0.1}"

PASS_COUNT=0
FAIL_COUNT=0

pass() { PASS_COUNT=$((PASS_COUNT + 1)); printf '[PASS] %s\n' "$1"; }
fail() { FAIL_COUNT=$((FAIL_COUNT + 1)); printf '[FAIL] %s\n' "$1" >&2; }

echo "=== AegisBox v2.2.0 — Smoke Test VM ==="
echo "Alvo: ${BASE_URL}"

# ------------------------------------------------------------------------------
# 1. Serviços UP & Healthy
# ------------------------------------------------------------------------------
svc_ok=1
if ! docker compose -p "${PROJECT}" -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" config >/dev/null 2>&1; then
  svc_ok=0
fi
for svc in mongodb vectordb ollama rag_api api talk_data scanner_worker caddy; do
  cname="${PROJECT}-${svc}-1"
  st="$(docker inspect -f '{{.State.Status}}' "${cname}" 2>/dev/null || echo missing)"
  hl="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "${cname}" 2>/dev/null || echo missing)"
  if [[ "${st}" != "running" || ( "${hl}" != "healthy" && "${hl}" != "none" ) ]]; then
    echo "   -> ${svc}: ${st}/${hl}" >&2
    svc_ok=0
  fi
done
if [[ "${svc_ok}" -eq 1 ]] && curl -skf --max-time 5 "${BASE_URL}/health" >/dev/null 2>&1; then
  pass "1. Serviços UP & Healthy (8/8 + HTTPS Caddy /health)"
else
  fail "1. Serviços UP & Healthy (verifique docker compose ps e logs)"
fi

# ------------------------------------------------------------------------------
# 2–6. Testes autenticados E2E via Python stdlib (sem dependências externas)
# ------------------------------------------------------------------------------
if [[ -z "${ADMIN_EMAIL:-}" || -z "${ADMIN_PASSWORD:-}" ]]; then
  echo "[INFO] Defina ADMIN_EMAIL e ADMIN_PASSWORD para correr os testes autenticados 2–6."
  fail "2. Login Admin (variáveis ADMIN_EMAIL/ADMIN_PASSWORD não definidas)"
  fail "3. Talk to Data + documento + citação [1] (requer login)"
  fail "4. Geração de documento + export .docx (requer login)"
  fail "5. Gráfico de barras renderizado (requer login)"
  fail "6. Cofre do funcionário A vs B (requer login)"
  echo "=== Resumo: ${PASS_COUNT}/6 PASS | ${FAIL_COUNT}/6 FAIL ==="
  exit 1
fi

python3 - "${BASE_URL}" <<'PYEOF'
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
import uuid

base = sys.argv[1].rstrip("/")
ctx = ssl._create_unverified_context()  # Certificado interno Caddy da VM de teste

passed = 0
failed = 0

def ok(msg):
    global passed
    passed += 1
    print(f"[PASS] {msg}")

def bad(msg):
    global failed
    failed += 1
    print(f"[FAIL] {msg}", file=sys.stderr)

def req(method, path, *, token=None, body=None, headers=None, timeout=180):
    hdrs = dict(headers or {})
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None and not isinstance(body, (bytes, bytearray)):
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif isinstance(body, (bytes, bytearray)):
        data = bytes(body)
    r = urllib.request.Request(base + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(r, context=ctx, timeout=timeout) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)

def login(email, password):
    st, raw, _ = req("POST", "/api/auth/login", body={"email": email, "password": password}, timeout=30)
    if st != 200:
        return None, f"HTTP {st}: {raw[:180].decode('utf-8', 'replace')}"
    data = json.loads(raw.decode("utf-8"))
    tok = data.get("token")
    return tok, ("ok" if tok else "sem token")

def register_if_allowed(name, email, password):
    st, raw, _ = req(
        "POST",
        "/api/auth/register",
        body={"name": name, "username": name.lower().replace(" ", ""), "email": email, "password": password, "confirm_password": password},
        timeout=30,
    )
    return st, raw[:200].decode("utf-8", "replace")

def multipart_upload(filename, content_bytes, scope="corporate"):
    boundary = "----AegisSmoke" + uuid.uuid4().hex
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"scope\"\r\n\r\n{scope}\r\n".encode(),
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{filename}\"\r\n"
            f"Content-Type: text/markdown\r\n\r\n"
        ).encode() + content_bytes + b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"

def wait_doc_ready(token, doc_id, timeout_s=120):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        st, raw, _ = req("GET", "/api/documents", token=token, timeout=20)
        if st == 200:
            docs = json.loads(raw.decode("utf-8")).get("documents", [])
            for d in docs:
                if d.get("id") == doc_id:
                    status = d.get("status")
                    if status == "ready":
                        return True, status
                    if status == "error":
                        return False, status
        time.sleep(3)
    return False, "timeout"

# --- 2. Login Admin ---
admin_email = os.environ["ADMIN_EMAIL"]
admin_pass = os.environ["ADMIN_PASSWORD"]
admin_tok, msg = login(admin_email, admin_pass)
if not admin_tok:
    bad(f"2. Login Admin falhou ({msg})")
    bad("3. Talk to Data + citação [1] (requer login)")
    bad("4. Geração de documento + export .docx (requer login)")
    bad("5. Gráfico de barras renderizado (requer login)")
    bad("6. Cofre do funcionário A vs B (requer login)")
    print(f"=== Sub-resumo checks 2–6: {passed}/5 PASS | {failed}/5 FAIL ===")
    sys.exit(1)

st_docs, raw_docs, _ = req("GET", "/api/documents", token=admin_tok, timeout=20)
if st_docs == 200:
    ok("2. Login Admin (JWT válido e /api/documents acessível)")
else:
    bad(f"2. Login Admin obteve JWT mas /api/documents devolveu HTTP {st_docs}")

# --- 3. Talk to Data + documento de exemplo + citação [1] ---
marker = f"AEGIS-SMOKE-{uuid.uuid4().hex[:8].upper()}"
sample_md = f"# Nota Interna de Teste\n\nO código de verificação oficial do piloto é **{marker}** e o prazo máximo de resposta é **48 horas**.\n"
body, ctype = multipart_upload(f"smoke_{marker}.md", sample_md.encode("utf-8"), scope="corporate")
st_up, raw_up, _ = req("POST", "/api/documents", token=admin_tok, body=body, headers={"Content-Type": ctype}, timeout=60)
doc_id = None
if st_up in (200, 201):
    res_up = json.loads(raw_up.decode("utf-8"))
    items = res_up.get("documents") or res_up.get("uploaded") or [res_up]
    doc_id = items[0].get("id") if items and isinstance(items[0], dict) else None
ready, st_name = (wait_doc_ready(admin_tok, doc_id) if doc_id else (False, "upload_failed"))
if ready:
    st_chat, raw_chat, _ = req(
        "POST",
        "/api/company-data/v1/chat/completions",
        token=admin_tok,
        body={"model": "cliente-dados:4b", "messages": [{"role": "user", "content": f"Qual é o código de verificação oficial mencionado na nota de teste {marker}?"}]},
        timeout=180,
    )
    if st_chat == 200:
        ans = json.loads(raw_chat.decode("utf-8"))["choices"][0]["message"]["content"]
        if marker in ans and "[1]" in ans:
            ok("3. Talk to Data + documento de exemplo + citação [1]")
        else:
            bad(f"3. Talk to Data respondeu mas faltou marcador/citação [1] (excerto: {ans[:180]!r})")
    else:
        bad(f"3. Talk to Data devolveu HTTP {st_chat}: {raw_chat[:180].decode('utf-8','replace')}")
else:
    bad(f"3. Upload/indexação do documento de teste falhou (HTTP {st_up}, status={st_name})")

# --- 4. Geração de documento (.md + .docx) ---
st_gen, raw_gen, _ = req(
    "POST",
    "/api/documents/generate",
    token=admin_tok,
    body={
        "template_id": "sop_interno",
        "title": "SOP Teste Smoke VM",
        "organization": "Empresa Piloto Lda.",
        "objective": "Validar geração de documentos offline na VM Debian 13.",
        "frameworks": ["rgpd"],
        "use_ai": False,
        "save_scope": "none",
    },
    timeout=60,
)
if st_gen == 200:
    gen_data = json.loads(raw_gen.decode("utf-8"))
    content = gen_data.get("content") or gen_data.get("markdown") or ""
    st_dx, raw_dx, _ = req("POST", "/api/documents/export-docx", token=admin_tok, body={"title": "SOP Teste Smoke VM", "content": content}, timeout=60)
    if st_dx == 200 and raw_dx[:2] == b"PK" and len(content) > 100:
        ok("4. Geração de documento (template PT/UE + export .docx OOXML válido)")
    else:
        bad(f"4. Export .docx inválido (HTTP {st_dx}, len={len(raw_dx)}, head={raw_dx[:4]!r})")
else:
    bad(f"4. /api/documents/generate devolveu HTTP {st_gen}: {raw_gen[:180].decode('utf-8','replace')}")

# --- 5. Gráfico de barras renderizado ---
tbl_md = "# Métricas Trimestrais Piloto\n\n| Trimestre | Documentos |\n|---|---:|\n| Q1 | 120 |\n| Q2 | 185 |\n| Q3 | 240 |\n"
b2, ct2 = multipart_upload(f"tabela_smoke_{uuid.uuid4().hex[:6]}.md", tbl_md.encode("utf-8"), scope="corporate")
st_t, raw_t, _ = req("POST", "/api/documents", token=admin_tok, body=b2, headers={"Content-Type": ct2}, timeout=60)
tdoc_id = None
if st_t in (200, 201):
    td = json.loads(raw_t.decode("utf-8"))
    titems = td.get("documents") or td.get("uploaded") or [td]
    tdoc_id = titems[0].get("id") if titems and isinstance(titems[0], dict) else None
tready, _ = (wait_doc_ready(admin_tok, tdoc_id) if tdoc_id else (False, "upload_failed"))
if tready:
    st_ch, raw_ch, _ = req(
        "POST",
        "/api/company-data/v1/chat/completions",
        token=admin_tok,
        body={"model": "cliente-dados:4b", "messages": [{"role": "user", "content": "Mostre um gráfico de barras dos Documentos por Trimestre das Métricas Trimestrais Piloto."}]},
        timeout=180,
    )
    if st_ch == 200:
        ans = json.loads(raw_ch.decode("utf-8"))["choices"][0]["message"]["content"]
        if ("<svg" in ans.lower()) or ("xychart-beta" in ans.lower()) or ("data:image/svg+xml" in ans.lower()):
            ok("5. Gráfico de barras renderizado (bloco gráfico/SVG presente)")
        else:
            bad(f"5. Resposta sem bloco SVG/xychart-beta (excerto: {ans[:220]!r})")
    else:
        bad(f"5. Pedido de gráfico devolveu HTTP {st_ch}")
else:
    bad(f"5. Upload/indexação da tabela de teste falhou (HTTP {st_t})")

# --- 6. Cofre do funcionário (isolamento A vs B e ADMIN) ---
user_a_email = os.environ.get("USER_A_EMAIL", "")
user_a_pass = os.environ.get("USER_A_PASSWORD", "")
user_b_email = os.environ.get("USER_B_EMAIL", "")
user_b_pass = os.environ.get("USER_B_PASSWORD", "")
auto_reg = os.environ.get("SMOKE_AUTO_REGISTER", "false").lower() == "true"

if not (user_a_email and user_b_email) and auto_reg:
    suf = uuid.uuid4().hex[:6]
    user_a_email, user_a_pass = f"smoke-a-{suf}@local.test", f"SmkA!{uuid.uuid4().hex[:12]}"
    user_b_email, user_b_pass = f"smoke-b-{suf}@local.test", f"SmkB!{uuid.uuid4().hex[:12]}"
    register_if_allowed("SmokeA", user_a_email, user_a_pass)
    register_if_allowed("SmokeB", user_b_email, user_b_pass)

if user_a_email and user_b_email:
    tok_a, ma = login(user_a_email, user_a_pass)
    tok_b, mb = login(user_b_email, user_b_pass)
    if not (tok_a and tok_b):
        bad(f"6. Cofre A vs B falhou no login (A={ma}, B={mb})")
    else:
        secret = f"COFRE-SECRETO-{uuid.uuid4().hex[:10].upper()}"
        pb, pct = multipart_upload(f"cofre_{secret}.md", f"# Nota Pessoal Confidencial\n\nSegredo exclusivo do utilizador A: **{secret}**.\n".encode("utf-8"), scope="personal")
        st_pa, raw_pa, _ = req("POST", "/api/documents", token=tok_a, body=pb, headers={"Content-Type": pct}, timeout=60)
        pdoc_id = None
        if st_pa in (200, 201):
            pda = json.loads(raw_pa.decode("utf-8"))
            pitems = pda.get("documents") or pda.get("uploaded") or [pda]
            pdoc_id = pitems[0].get("id") if pitems and isinstance(pitems[0], dict) else None
        if not pdoc_id:
            bad(f"6. Utilizador A não conseguiu guardar no cofre pessoal (HTTP {st_pa})")
        else:
            st_b_get, _, _ = req("GET", f"/api/documents/{pdoc_id}/content", token=tok_b, timeout=20)
            st_adm_get, _, _ = req("GET", f"/api/documents/{pdoc_id}/content", token=admin_tok, timeout=20)
            st_b_list, raw_b_list, _ = req("GET", "/api/documents", token=tok_b, timeout=20)
            b_sees_id = pdoc_id in raw_b_list.decode("utf-8", "replace")
            if st_b_get in (403, 404) and st_adm_get in (403, 404) and not b_sees_id:
                ok("6. Cofre do funcionário (A isola de B e de ADMIN — HTTP 403/404)")
            else:
                bad(f"6. FUGA DE ISOLAMENTO! B_get={st_b_get}, ADMIN_get={st_adm_get}, B_list_has_id={b_sees_id}")
else:
    bad("6. Cofre A vs B NÃO EXECUTADO (forneça USER_A/USER_B ou SMOKE_AUTO_REGISTER=true com registo aberto)")

print(f"=== Sub-resumo checks 2–6: {passed}/5 PASS | {failed}/5 FAIL ===")
sys.exit(0 if failed == 0 else 1)
PYEOF
rc=$?
if [[ "${rc}" -eq 0 && "${FAIL_COUNT}" -eq 0 ]]; then
  echo "=== Smoke Test concluído: 6/6 PASS ==="
  exit 0
else
  echo "=== Smoke Test concluído com falhas (ver linhas [FAIL] acima) ===" >&2
  exit 1
fi
