import { Link } from 'react-router-dom';
import { ArrowUpRight, Lock, Scale, ShieldCheck } from 'lucide-react';
import { ThemeSelector } from '@librechat/client';
import { TStartupConfig } from 'librechat-data-provider';
import { ErrorMessage } from '~/components/Auth/ErrorMessage';
import { hasPublishedPolicies } from '~/utils/policies';
import { TranslationKeys, useLocalize } from '~/hooks';
import SocialLoginRender from './SocialLoginRender';
import { BlinkAnimation } from './BlinkAnimation';
import LegalConsent from './LegalConsent';
import { Banner } from '../Banners';
import Footer from './Footer';
import { cn } from '~/utils';

function AuthLayout({
  children,
  header,
  isFetching,
  startupConfig,
  startupConfigError,
  pathname,
  error,
}: {
  children: React.ReactNode;
  header: React.ReactNode;
  isFetching: boolean;
  startupConfig: TStartupConfig | null | undefined;
  startupConfigError: unknown | null | undefined;
  pathname: string;
  error: TranslationKeys | null;
}) {
  const localize = useLocalize();

  const hasStartupConfigError = startupConfigError !== null && startupConfigError !== undefined;
  const isRegister = pathname.includes('register');
  const isLogin = !pathname.includes('2fa') && pathname.includes('login');
  const showsSocialLogin = isLogin || isRegister;
  /** Both ways in state it, rather than the layout guessing which of them can
   *  create an account. That guess is not available here: account creation
   *  also happens on a first provider sign-in, on a first LDAP sign-in through
   *  the ordinary form, and is gated server-side by ALLOW_SOCIAL_REGISTRATION,
   *  which the startup payload does not carry. The sentence is about
   *  continuing, which is what both screens do, and it names the same policies
   *  the footer bar linked, so a screen states them once. */
  const hasPolicies = hasPublishedPolicies(startupConfig);
  /** Registration states it under its own submit button, where it is read
   *  before the account is created rather than below however many provider
   *  buttons a deployment configured, and it renders that form only once the
   *  config has loaded without error. The login screen has no submit button of
   *  its own to sit under, so there the layout states it below the providers,
   *  for as long as it knows the policies: a background refetch must not swap
   *  the sentence for the bar and back. */
  const registrationStatesConsent =
    isRegister && hasPolicies && !hasStartupConfigError && !isFetching;
  const statesConsentBelowProviders = isLogin && hasPolicies;
  /** The bar is dropped exactly when the sentence is on the screen, so a
   *  reader never meets both and never meets neither. */
  const statesConsent = registrationStatesConsent || statesConsentBelowProviders;
  const isTwoFactorSetup = pathname === '/login/2fa/setup';
  const DisplayError = () => {
    if (hasStartupConfigError) {
      return (
        <div className="mx-auto sm:max-w-sm">
          <ErrorMessage>{localize('com_auth_error_login_server')}</ErrorMessage>
        </div>
      );
    } else if (error === 'com_auth_error_invalid_reset_token') {
      return (
        <div className="mx-auto sm:max-w-sm">
          <ErrorMessage>
            {localize('com_auth_error_invalid_reset_token')}{' '}
            <a
              className="text-accent-primary font-semibold hover:underline"
              href="/forgot-password"
            >
              {localize('com_auth_click_here')}
            </a>{' '}
            {localize('com_auth_to_try_again')}
          </ErrorMessage>
        </div>
      );
    } else if (error != null && error) {
      return (
        <div className="mx-auto sm:max-w-sm">
          <ErrorMessage>{localize(error)}</ErrorMessage>
        </div>
      );
    }
    return null;
  };

  return (
    <div className="bg-surface-primary relative flex min-h-screen flex-col lg:grid lg:grid-cols-12">
      {/* Executive Brand Showcase Panel (Desktop) */}
      <aside className="relative hidden overflow-hidden bg-[#060C1B] text-slate-100 lg:col-span-6 lg:flex lg:flex-col lg:justify-between xl:col-span-7">
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-cover bg-center bg-no-repeat opacity-90"
          style={{ backgroundImage: "url('/assets/aegisbox/aegisbox-hero-vault.png')" }}
        />
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-gradient-to-br from-[#050914]/95 via-[#070E20]/85 to-[#060B18]/45"
        />

        <div className="relative z-10 flex items-center justify-between px-10 pt-9">
          <div className="flex items-center gap-3">
            <img
              src="/assets/aegisbox/aegisbox-emblem.png"
              alt="AegisBox Europe"
              className="h-10 w-10 rounded-xl object-cover ring-1 ring-white/20"
            />
            <div>
              <div className="text-sm font-semibold tracking-tight text-white">AegisBox Europe</div>
              <div className="text-[11px] font-medium text-slate-300">
                IA Privada · Soberania Digital UE
              </div>
            </div>
          </div>
          <Link
            to="/lp"
            className="inline-flex items-center gap-1 rounded-full border border-white/15 bg-white/5 px-3 py-1.5 text-xs font-medium text-slate-200 backdrop-blur-md transition-colors hover:border-white/30 hover:bg-white/10"
          >
            Conhecer a Plataforma
            <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>

        <div className="relative z-10 max-w-xl px-10 py-10">
          <div className="inline-flex items-center gap-2 rounded-full border border-emerald-400/25 bg-emerald-500/10 px-3 py-1 text-[11px] font-semibold tracking-[0.14em] text-emerald-300 uppercase">
            100% On-Premise · Zero Nuvem Externa
          </div>
          <h2 className="mt-5 text-3xl font-semibold tracking-tight text-white xl:text-4xl xl:leading-[1.12]">
            IA Privada. Resiliência Cibernética. Soberania Digital.
          </h2>
          <p className="mt-4 text-sm leading-relaxed text-slate-300 xl:text-base">
            Opere modelos europeus locais sobre os documentos da sua organização com isolamento por
            utilizador e auditoria contínua de conformidade.
          </p>

          <div className="mt-8 space-y-3">
            {[
              {
                icon: Lock,
                title: 'Sigilo Profissional Garantido',
                desc: 'Base Legal PT/UE, biblioteca corporativa e ficheiros privados em PostgreSQL RLS.',
              },
              {
                icon: Scale,
                title: 'Validação Contratual & Grafo Verificável',
                desc: 'Auditoria automática de cláusulas RGPD, NIS2 e DORA com citações exatas.',
              },
              {
                icon: ShieldCheck,
                title: 'Infraestrutura Soberana Portugal & UE',
                desc: 'Execução local via Ollama (AMALIA-9B PT-PT + bge-m3) protegida por Caddy TLS 1.3.',
              },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <div
                  key={item.title}
                  className="flex items-start gap-3 rounded-xl border border-white/10 bg-white/[0.04] p-3.5 backdrop-blur-md"
                >
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-500/20 text-blue-300">
                    <Icon className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <div>
                    <div className="text-xs font-semibold text-white">{item.title}</div>
                    <div className="mt-0.5 text-xs text-slate-400">{item.desc}</div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="relative z-10 flex items-center justify-between border-t border-white/10 px-10 py-5 text-xs text-slate-400">
          <span>AegisBox Europe v2.1.3 · Debian 12 / Docker Isolado</span>
          <Link to="/lp" className="font-medium text-blue-300 hover:text-blue-200">
            Ver página de apresentação (/lp) →
          </Link>
        </div>
      </aside>

      {/* Right Authentication Panel */}
      <div className="bg-surface-primary relative flex min-h-screen flex-col justify-between lg:col-span-6 xl:col-span-5">
        <Banner />
        <div className="px-6 pt-6 lg:hidden">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <img
                src="/assets/aegisbox/aegisbox-emblem.png"
                alt="AegisBox Europe"
                className="h-8 w-8 rounded-lg object-cover ring-1 ring-black/10 dark:ring-white/15"
              />
              <span className="text-text-primary text-sm font-semibold">AegisBox Europe</span>
            </div>
            <Link to="/lp" className="text-xs font-medium text-blue-600 dark:text-blue-400">
              Apresentação
            </Link>
          </div>
        </div>

        <div className="flex grow flex-col justify-center py-6">
          <BlinkAnimation active={isFetching}>
            <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center overflow-hidden rounded-2xl shadow-md ring-1 ring-black/10 dark:ring-white/15">
              <img
                src="/assets/aegisbox/aegisbox-emblem.png"
                onError={(e) => {
                  e.currentTarget.src = '/assets/logo.svg';
                }}
                className="h-full w-full object-cover"
                alt={localize('com_ui_logo', { 0: startupConfig?.appTitle ?? 'AegisBox' })}
              />
            </div>
          </BlinkAnimation>
          <DisplayError />

          <main className="flex items-center justify-center">
            <div
              className={cn(
                'bg-surface-primary overflow-hidden px-6 py-4 sm:rounded-xl',
                isTwoFactorSetup ? 'w-11/12 max-w-lg' : 'w-authPageWidth sm:max-w-md',
              )}
            >
              {!hasStartupConfigError && !isFetching && header && (
                <h1 className="text-text-primary mb-4 text-center text-2xl font-semibold tracking-tight select-none sm:text-3xl">
                  {header}
                </h1>
              )}
              {children}
              {showsSocialLogin && (
                <SocialLoginRender startupConfig={startupConfig} showPasskey={isLogin} />
              )}
              {statesConsentBelowProviders && <LegalConsent startupConfig={startupConfig} />}
            </div>
          </main>
        </div>

        <div className="flex items-center justify-between px-4 pb-4">
          <ThemeSelector />
          {!statesConsent && <Footer startupConfig={startupConfig} />}
        </div>
      </div>
    </div>
  );
}

export default AuthLayout;
