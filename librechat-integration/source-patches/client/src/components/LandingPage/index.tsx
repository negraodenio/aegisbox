import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  Building2,
  CheckCircle2,
  Cpu,
  Database,
  FileSearch,
  Globe2,
  HardDrive,
  Lock,
  MessageSquare,
  Network,
  Scale,
  Server,
  ShieldCheck,
  Sparkles,
  Users,
  XCircle,
} from 'lucide-react';

const CAPABILITIES = [
  {
    icon: MessageSquare,
    accent: 'from-blue-500/20 to-indigo-500/20 text-blue-600 dark:text-blue-400',
    title: 'Chat IA Soberano & Talk to Data',
    tag: '3 Camadas RAG',
    desc: 'Consulte documentos corporativos partilhados, rascunhos privados por utilizador e Base Legal PT/UE oficial sem enviar um único byte para APIs externas.',
  },
  {
    icon: FileSearch,
    accent: 'from-emerald-500/20 to-teal-500/20 text-emerald-600 dark:text-emerald-400',
    title: 'Inteligência Documental & Estúdio',
    tag: 'Auditoria & Minutas',
    desc: 'Valide contratos e políticas contra cláusulas obrigatórias RGPD, NIS2 e DORA, compare versões lado a lado e gere documentos DOCX estruturados.',
  },
  {
    icon: Network,
    accent: 'from-violet-500/20 to-indigo-500/20 text-violet-600 dark:text-violet-400',
    title: 'Grafo de Conhecimento & GraphRAG',
    tag: 'Rastreabilidade Total',
    desc: 'Extração automática de entidades, obrigações legais, artigos e evidências verificáveis em PostgreSQL nativo com pesquisa híbrida Vector + Lexical + Grafo.',
  },
  {
    icon: ShieldCheck,
    accent: 'from-sky-500/20 to-cyan-500/20 text-sky-600 dark:text-sky-400',
    title: 'Cibersegurança & Conformidade UE',
    tag: 'Trivy · Gitleaks · Syft',
    desc: 'Avaliação contínua de vulnerabilidades, segredos, SBOMs e maturidade AI Security alinhada com EU AI Act, NIS2, DORA e ISO/IEC 27001.',
  },
  {
    icon: Database,
    accent: 'from-amber-500/20 to-orange-500/20 text-amber-600 dark:text-amber-400',
    title: 'Ingestão Adaptativa Inteligente',
    tag: 'Eficiência de RAM',
    desc: 'Chunking especializado para diplomas jurídicos, contratos e tabelas, embeddings locais BGE-M3 e gestão automática de recursos (Economy, Balanced, Performance).',
  },
  {
    icon: Users,
    accent: 'from-rose-500/20 to-pink-500/20 text-rose-600 dark:text-rose-400',
    title: 'Multi-Tenant & Governação Nativa',
    tag: 'Isolamento RLS Force',
    desc: 'O 1.º utilizador é Administrador automático. Toda a equipa opera no seu espaço isolado por organização; apenas admins gerem utilizadores e biblioteca partilhada.',
  },
] as const;

const PROFILES = [
  {
    name: 'Entry — 16 GB RAM',
    badge: 'Equipas & Consultórios',
    cpu: '4+ vCPUs · SSD NVMe',
    desc: 'Core IA local (Ministral 3B), RAG 3 camadas, Centro de Controlo completo e auditorias de segurança on-demand.',
    featured: false,
  },
  {
    name: 'Mid — 32 GB RAM',
    badge: 'Recomendado',
    cpu: '6–8 vCPUs · SSD NVMe',
    desc: 'Stack completo com embeddings BGE-M3, modelos europeus 7B/8B (Mistral / Amália / Teuken), GraphRAG contínuo e conformidade UE.',
    featured: true,
  },
  {
    name: 'Enterprise — 64 GB+ RAM',
    badge: 'Sociedades & Grupos',
    cpu: '8–16 vCPUs · NVMe RAID',
    desc: 'Concorrência elevada para dezenas de utilizadores simultâneos, modelos de raciocínio local maiores e sensores de rede opcionais.',
    featured: false,
  },
] as const;

const COMPARISON = [
  {
    criterion: 'Residência dos Documentos',
    cloud: 'Enviados para servidores terceiros fora do controlo interno',
    aegis: '100% dentro das suas instalações (Linux Appliance / On-Premise)',
  },
  {
    criterion: 'Sigilo Profissional & RGPD',
    cloud: 'Risco contratual, sub-processadores e retenção de prompts',
    aegis: 'Zero saída externa · PostgreSQL RLS (Force) + isolamento por utilizador',
  },
  {
    criterion: 'Modelos de Linguagem',
    cloud: 'Dependência de fornecedor único e alterações opacas',
    aegis: 'Modelos europeus locais (Mistral / Ministral) via Ollama offline',
  },
  {
    criterion: 'Transporte & Acesso LAN',
    cloud: 'Exposto à Internet pública',
    aegis: 'Caddy TLS 1.3 integrado no arranque, zero portas de BD expostas',
  },
  {
    criterion: 'Previsibilidade de Custos',
    cloud: 'Faturação por token e por assento sem teto fixo',
    aegis: 'Hardware próprio ou servidor local com custo previsível',
  },
] as const;

export default function LandingPage() {
  useEffect(() => {
    document.title = 'AegisBox Europe — IA Privada, Cibersegurança & Soberania Digital';
  }, []);

  return (
    <div className="min-h-screen bg-[#060B18] text-slate-100 selection:bg-blue-500/30 selection:text-white">
      {/* Top Navbar */}
      <header className="sticky top-0 z-40 border-b border-white/10 bg-[#060B18]/85 backdrop-blur-xl">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-5 py-3.5 md:px-8">
          <a href="#topo" className="flex items-center gap-3">
            <img
              src="/assets/aegisbox/aegisbox-emblem.png"
              alt="AegisBox Europe"
              className="h-9 w-9 rounded-xl object-cover ring-1 ring-white/15"
            />
            <div>
              <div className="text-sm font-semibold tracking-tight text-white">AegisBox Europe</div>
              <div className="text-[11px] font-medium text-slate-400">
                IA Privada · Soberania Digital UE
              </div>
            </div>
          </a>

          <nav
            aria-label="Navegação da apresentação"
            className="hidden items-center gap-7 text-xs font-medium text-slate-300 md:flex"
          >
            <a href="#topo" className="transition-colors hover:text-white">
              Soberania
            </a>
            <a href="#plataforma" className="transition-colors hover:text-white">
              Plataforma
            </a>
            <a href="#hardware" className="transition-colors hover:text-white">
              Hardware Micro-PC
            </a>
            <a href="#seguranca" className="transition-colors hover:text-white">
              Segurança &amp; RGPD
            </a>
          </nav>

          <div className="flex items-center gap-2.5">
            <Link
              to="/c/new"
              className="hidden rounded-lg border border-white/15 px-3.5 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-white/30 hover:bg-white/5 sm:inline-flex"
            >
              Abrir Workspace
            </Link>
            <Link
              to="/login"
              className="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-blue-600 to-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-blue-950/50 transition-all hover:from-blue-500 hover:to-indigo-500"
            >
              Entrar na Plataforma
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>
        </div>
      </header>

      {/* Full-Bleed Architectural Hero */}
      <section id="topo" className="relative overflow-hidden border-b border-white/10">
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-cover bg-center bg-no-repeat opacity-90"
          style={{ backgroundImage: "url('/assets/aegisbox/aegisbox-hero-vault.png')" }}
        />
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-gradient-to-r from-[#050914] via-[#060D1E]/90 to-[#060D1E]/35"
        />
        <div
          aria-hidden="true"
          className="absolute inset-x-0 bottom-0 h-28 bg-gradient-to-t from-[#060B18] to-transparent"
        />

        <div className="relative mx-auto max-w-7xl px-5 pt-16 pb-20 md:px-8 md:pt-24 md:pb-28">
          <div className="max-w-2xl">
            <div className="inline-flex items-center gap-2 rounded-full border border-emerald-400/25 bg-emerald-500/10 px-3.5 py-1 text-[11px] font-semibold tracking-[0.14em] text-emerald-300 uppercase">
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              IA PRIVADA · SOBERANIA DIGITAL UE · 100% ON-PREMISE
            </div>

            <h1 className="mt-6 text-4xl font-semibold tracking-tight text-white sm:text-5xl lg:text-6xl lg:leading-[1.06]">
              Inteligência Artificial Privada.{' '}
              <span className="bg-gradient-to-r from-blue-300 via-sky-200 to-emerald-300 bg-clip-text text-transparent">
                Dentro das Suas Paredes.
              </span>
            </h1>

            <p className="mt-5 max-w-xl text-base leading-relaxed text-slate-300 sm:text-lg">
              A plataforma europeia tudo-em-um para escritórios de advocacia, saúde, finanças e
              indústria regulada: Chat com Documentos, Validação RGPD/NIS2/DORA, Grafo de
              Conhecimento e Cibersegurança — tudo a correr localmente sem nuvem externa.
            </p>

            <div className="mt-8 flex flex-wrap items-center gap-3.5">
              <Link
                to="/login"
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600 px-6 py-3.5 text-sm font-semibold text-white shadow-xl shadow-blue-950/60 transition-all hover:from-blue-500 hover:to-indigo-500"
              >
                Aceder ao AegisBox
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <a
                href="#hardware"
                className="inline-flex items-center gap-2 rounded-xl border border-white/20 bg-white/5 px-6 py-3.5 text-sm font-medium text-white backdrop-blur-md transition-colors hover:border-white/35 hover:bg-white/10"
              >
                <Server className="h-4 w-4 text-blue-300" aria-hidden="true" />
                Explorar Hardware Micro-PC
              </a>
            </div>
          </div>

          {/* 4 Executive Telemetry Metric Pills */}
          <div className="mt-14 grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
            {[
              {
                icon: Lock,
                title: '100% On-Premise',
                sub: 'Zero saída de dados para nuvens ou modelos públicos',
              },
              {
                icon: Scale,
                title: '1 430+ Diplomas PT/UE',
                sub: 'Base Legal Europeia em 25 setores pronta a consultar',
              },
              {
                icon: Building2,
                title: 'PostgreSQL RLS Multi-Tenant',
                sub: 'Isolamento criptográfico e documental entre equipas',
              },
              {
                icon: Cpu,
                title: 'Modelos Europeus Locais',
                sub: 'Ministral / Mistral + embeddings BGE-M3 em Ollama offline',
              },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <div
                  key={item.title}
                  className="rounded-2xl border border-white/10 bg-white/[0.04] p-4 backdrop-blur-md"
                >
                  <div className="flex items-center gap-2.5">
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-500/15 text-blue-300">
                      <Icon className="h-4 w-4" aria-hidden="true" />
                    </div>
                    <div className="text-sm font-semibold text-white">{item.title}</div>
                  </div>
                  <p className="mt-2 text-xs leading-relaxed text-slate-400">{item.sub}</p>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Capabilities Grid */}
      <section id="plataforma" className="mx-auto max-w-7xl px-5 py-20 md:px-8">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="max-w-2xl">
            <div className="text-xs font-semibold tracking-[0.16em] text-blue-400 uppercase">
              ARQUITETURA INTEGRADA v2.1.3
            </div>
            <h2 className="mt-2 text-3xl font-semibold tracking-tight text-white sm:text-4xl">
              Seis motores num único appliance soberano
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-slate-400 sm:text-base">
              Em vez de ferramentas soltas em servidores externos, o AegisBox unifica conversa
              privada, auditoria contratual, grafo verificável e controlo de acessos na sua rede.
            </p>
          </div>
          <Link
            to="/control-center"
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-blue-300 transition-colors hover:text-blue-200"
          >
            Abrir Centro de Controlo
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>

        <div className="mt-10 grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
          {CAPABILITIES.map((cap) => {
            const Icon = cap.icon;
            return (
              <article
                key={cap.title}
                className="group rounded-2xl border border-white/10 bg-slate-900/55 p-6 transition-all hover:border-blue-400/40 hover:bg-slate-900/85"
              >
                <div className="flex items-center justify-between gap-3">
                  <div
                    className={`flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br ${cap.accent} ring-1 ring-white/10`}
                  >
                    <Icon className="h-5 w-5" aria-hidden="true" />
                  </div>
                  <span className="rounded-full border border-white/10 bg-white/5 px-2.5 py-1 text-[11px] font-medium text-slate-300">
                    {cap.tag}
                  </span>
                </div>
                <h3 className="mt-5 text-base font-semibold text-white">{cap.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-slate-400">{cap.desc}</p>
              </article>
            );
          })}
        </div>
      </section>

      {/* Hardware Micro-PC Showcase */}
      <section
        id="hardware"
        className="border-y border-white/10 bg-gradient-to-b from-slate-950 to-[#060B18] py-20"
      >
        <div className="mx-auto grid max-w-7xl grid-cols-1 items-center gap-12 px-5 md:px-8 lg:grid-cols-12">
          <div className="lg:col-span-6">
            <div className="relative overflow-hidden rounded-3xl border border-white/15 bg-slate-950 p-2 shadow-2xl shadow-blue-950/40">
              <img
                src="/assets/aegisbox/aegisbox-appliance.png"
                alt="AegisBox Europe Hardware Micro-PC Appliance"
                className="aspect-video w-full rounded-2xl object-cover"
              />
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 px-3 pb-1 text-xs text-slate-300">
                <span className="inline-flex items-center gap-2 font-medium text-white">
                  <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" />
                  Debian 12 Minimal + Caddy TLS 1.3 Integrado
                </span>
                <span className="text-slate-400">Plug &amp; Play LAN · Porta 443</span>
              </div>
            </div>
          </div>

          <div className="lg:col-span-6">
            <div className="inline-flex items-center gap-2 text-xs font-semibold tracking-[0.16em] text-emerald-400 uppercase">
              <HardDrive className="h-4 w-4" aria-hidden="true" />
              LINUX MICRO-PC EDITION
            </div>
            <h2 className="mt-2 text-3xl font-semibold tracking-tight text-white sm:text-4xl">
              Um cofre digital silencioso na secretária do escritório
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-slate-400 sm:text-base">
              Dimensionado para eficiência máxima de memória em Debian 12 com Docker Compose
              isolado, HTTPS nativo via Caddy e backups verificados por SHA-256.
            </p>

            <div className="mt-6 space-y-3">
              {PROFILES.map((prof) => (
                <div
                  key={prof.name}
                  className={`rounded-2xl border p-4 transition-colors ${
                    prof.featured
                      ? 'border-blue-500/50 bg-blue-950/25'
                      : 'border-white/10 bg-white/[0.03]'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-sm font-semibold text-white">{prof.name}</div>
                    <div className="flex items-center gap-2">
                      <span className="text-[11px] text-slate-400">{prof.cpu}</span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                          prof.featured
                            ? 'bg-blue-500/20 text-blue-200'
                            : 'bg-white/10 text-slate-300'
                        }`}
                      >
                        {prof.badge}
                      </span>
                    </div>
                  </div>
                  <p className="mt-1.5 text-xs leading-relaxed text-slate-400">{prof.desc}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Comparison Matrix */}
      <section id="seguranca" className="mx-auto max-w-7xl px-5 py-20 md:px-8">
        <div className="max-w-2xl">
          <div className="inline-flex items-center gap-2 text-xs font-semibold tracking-[0.16em] text-blue-400 uppercase">
            <Globe2 className="h-4 w-4" aria-hidden="true" />
            SOBERANIA &amp; CONFORMIDADE
          </div>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-white sm:text-4xl">
            Por que motivo empresas reguladas abandonam a nuvem pública
          </h2>
        </div>

        <div className="mt-8 overflow-hidden rounded-2xl border border-white/10 bg-slate-900/50">
          <div className="grid grid-cols-1 border-b border-white/10 bg-white/[0.03] px-5 py-3.5 text-xs font-semibold tracking-wider uppercase md:grid-cols-12">
            <div className="text-slate-400 md:col-span-4">Critério</div>
            <div className="mt-1 text-rose-300 md:col-span-4 md:mt-0">IA em Nuvem Pública</div>
            <div className="mt-1 text-emerald-300 md:col-span-4 md:mt-0">
              AegisBox Europe On-Premise
            </div>
          </div>
          {COMPARISON.map((row) => (
            <div
              key={row.criterion}
              className="grid grid-cols-1 gap-3 border-b border-white/5 px-5 py-4 text-sm last:border-b-0 md:grid-cols-12 md:items-center"
            >
              <div className="font-medium text-white md:col-span-4">{row.criterion}</div>
              <div className="flex items-start gap-2 text-xs text-slate-400 md:col-span-4">
                <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
                <span>{row.cloud}</span>
              </div>
              <div className="flex items-start gap-2 text-xs font-medium text-slate-100 md:col-span-4">
                <CheckCircle2
                  className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400"
                  aria-hidden="true"
                />
                <span>{row.aegis}</span>
              </div>
            </div>
          ))}
        </div>

        {/* Executive Bottom CTA */}
        <div className="mt-14 flex flex-col items-start justify-between gap-6 rounded-3xl border border-blue-500/30 bg-gradient-to-r from-blue-950/60 via-slate-900 to-emerald-950/40 p-8 md:flex-row md:items-center">
          <div>
            <h3 className="text-2xl font-semibold text-white">
              Pronto para trabalhar com IA privada sob total controlo?
            </h3>
            <p className="mt-2 max-w-xl text-sm text-slate-300">
              Inicie sessão na instância local para consultar documentos corporativos, validar
              contratos em segundos ou gerir a equipa no Centro de Controlo.
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            <Link
              to="/login"
              className="inline-flex items-center gap-2 rounded-xl bg-white px-5 py-3 text-sm font-semibold text-slate-950 shadow-lg transition-colors hover:bg-slate-100"
            >
              Entrar agora
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
            <Link
              to="/company-documents"
              className="inline-flex items-center gap-2 rounded-xl border border-white/20 px-5 py-3 text-sm font-medium text-white transition-colors hover:bg-white/10"
            >
              Documentos da Empresa
            </Link>
          </div>
        </div>
      </section>

      <footer className="border-t border-white/10 py-8 text-center text-xs text-slate-500">
        AegisBox Europe v2.1.3 · IA Privada · Resiliência Cibernética · Soberania Digital Europeia
      </footer>
    </div>
  );
}
