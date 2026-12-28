import { useMemo, useCallback, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Briefcase, FilePlus2, GitCompare, Scale, ShieldCheck, Sparkles } from 'lucide-react';
import { EModelEndpoint } from 'librechat-data-provider';
import { ChatStarters } from '@librechat/chat/components';
import {
  useGetAssistantDocsQuery,
  useGetEndpointsQuery,
  useGetStartupConfig,
} from '~/data-provider';
import { useChatContext, useAgentsMapContext, useAssistantsMapContext } from '~/Providers';
import { useOptionalChatFormContext } from '~/Providers/ChatFormContext';
import { getIconEndpoint, getEntity, getModelSpec } from '~/utils';
import { useSubmitMessage } from '~/hooks';

const COMPLIANCE_PROMPT =
  'Avalia se o seguinte contrato ou processo exige compliance (RGPD/CNPD, NIS2, DORA, EU AI Act ou Código do Trabalho PT) com base na Base Legal PT/UE e nas políticas da empresa: ';

const PROFESSION_PLAYBOOKS: Array<{
  id: string;
  label: string;
  items: Array<{ title: string; prompt: string }>;
}> = [
  {
    id: 'legal',
    label: 'Advocacia & Contratos',
    items: [
      {
        title: 'Auditar cláusulas de risco',
        prompt:
          'Atua como advogado sénior em Portugal. Analisa o contrato consultado e entrega em tabela: Cláusula, Risco (Alto/Médio), Omissão face à lei PT/RGPD e Sugestão de redação alternativa em pt-PT. Cita as fontes consultadas.',
      },
      {
        title: 'Extrair prazos & multas',
        prompt:
          'Extrai exclusivamente em tabela todas as datas limite, prazos de pré-aviso, renovações automáticas e penalidades contratuais presentes no documento. Se algum item não existir, indica "Não especificado".',
      },
      {
        title: 'Responder ao cliente',
        prompt:
          'Redige um email cordial e rigoroso em português europeu (pt-PT) para o cliente resumindo os 3 principais pontos de negociação deste contrato e os próximos passos em 48 horas.',
      },
    ],
  },
  {
    id: 'compliance',
    label: 'Compliance & RGPD',
    items: [
      {
        title: 'Verificar RGPD Art. 28.º',
        prompt:
          'Verifica se o documento cumpre todos os requisitos do Artigo 28.º do RGPD e da Lei n.º 58/2019 (subcontratação, prazos 24h/72h CNPD, retenção e residência na UE). Lista lacunas por prioridade.',
      },
      {
        title: 'Checklist NIS2 & DORA',
        prompt:
          'Compara as políticas/contratos da empresa com os requisitos da NIS2 e DORA na base legal PT/UE. Indica: Conformes, Em Falta e Plano de correção em 30 dias.',
      },
      {
        title: 'Triagem EU AI Act',
        prompt:
          'Avalia o caso descrito à luz do Regulamento (UE) 2024/1689 (EU AI Act): nível de risco, transparência, supervisão humana e necessidade de AIPD junto da CNPD.',
      },
    ],
  },
  {
    id: 'exec',
    label: 'Direção & Gestão',
    items: [
      {
        title: 'Resumo executivo 10 linhas',
        prompt:
          'Resume o documento ou questão em português europeu (pt-PT) para leitura em 1 minuto pela administração: 1) Tema central, 2) 3 riscos/oportunidades com impacto financeiro, 3) Decisão recomendada.',
      },
      {
        title: 'Matriz de responsabilidades',
        prompt:
          'Com base no procedimento ou projeto consultado, cria uma matriz RACI objetiva (Tarefa, Responsável, Aprovador, Prazo e Evidência necessária).',
      },
      {
        title: 'Preparar ata de reunião',
        prompt:
          'Transforma as notas abaixo numa ata profissional em pt-PT contendo: Pontos discutidos, Decisões tomadas, Responsáveis e Prazos: ',
      },
    ],
  },
  {
    id: 'hr',
    label: 'RH & Laboral PT',
    items: [
      {
        title: 'Rever acordo teletrabalho',
        prompt:
          'Analisa este acordo ou minuta à luz do Código do Trabalho português (regime de teletrabalho, equipamentos, despesas adicionais, SST e dever de desligamento) e aponta melhorias.',
      },
      {
        title: 'Política interna clara',
        prompt:
          'Redige em português europeu claro e acessível uma política interna pronta a distribuir aos colaboradores sobre proteção de dados, sigilo profissional e uso seguro de IA privada.',
      },
      {
        title: 'Comunicação à equipa',
        prompt:
          'Escreve uma nota interna breve (3 parágrafos) para enviar à equipa explicando as novas regras operacionais e onde encontrar os modelos aprovados nos Documentos da Empresa.',
      },
    ],
  },
];

function AegisQuickActions() {
  const navigate = useNavigate();
  const form = useOptionalChatFormContext();
  const [activePlaybook, setActivePlaybook] = useState(PROFESSION_PLAYBOOKS[0].id);

  const fillComposer = (text: string) => {
    form?.setValue('text', text, { shouldDirty: true });
    window.document.querySelector<HTMLTextAreaElement>('textarea')?.focus();
  };

  const currentGroup =
    PROFESSION_PLAYBOOKS.find((grp) => grp.id === activePlaybook) ?? PROFESSION_PLAYBOOKS[0];

  const cards = [
    {
      key: 'validate',
      icon: ShieldCheck,
      topAccent: 'border-t-[3px] border-t-emerald-600',
      iconTone: 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300',
      title: 'Validar documento & compliance',
      subtitle: 'Detete riscos, leis revogadas e lacunas RGPD, NIS2 ou DORA.',
      onClick: () => navigate('/company-documents'),
    },
    {
      key: 'create',
      icon: FilePlus2,
      topAccent: 'border-t-[3px] border-t-indigo-600',
      iconTone: 'bg-indigo-500/12 text-indigo-700 dark:text-indigo-300',
      title: 'Criar documento conforme',
      subtitle: 'Gere contratos, DPA, políticas ou SOP prontos em Word (.DOCX).',
      onClick: () => navigate('/company-documents?action=create'),
    },
    {
      key: 'triage',
      icon: Scale,
      topAccent: 'border-t-[3px] border-t-amber-500',
      iconTone: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
      title: 'Preciso de compliance?',
      subtitle: 'Pergunte quais normas PT/UE se aplicam ao seu contrato ou processo.',
      onClick: () => {
        form?.setValue('text', COMPLIANCE_PROMPT, { shouldDirty: true });
        window.document.querySelector<HTMLTextAreaElement>('textarea')?.focus();
      },
    },
    {
      key: 'compare',
      icon: GitCompare,
      topAccent: 'border-t-[3px] border-t-teal-600',
      iconTone: 'bg-teal-500/12 text-teal-700 dark:text-teal-300',
      title: 'Comparar versões',
      subtitle: 'Compare cláusulas, valores, datas e pontuação de conformidade.',
      onClick: () => navigate('/company-documents?action=compare'),
    },
  ];

  return (
    <div className="mx-auto mt-2 mb-4 w-full max-w-2xl px-2" data-testid="quick-actions">
      <p className="mb-2.5 text-center text-[11px] font-semibold tracking-wide text-amber-800/90 uppercase dark:text-amber-300/90">
        Ações rápidas · IA Privada &amp; Compliance PT/UE
      </p>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {cards.map(({ key, icon: Icon, topAccent, iconTone, title, subtitle, onClick }) => (
          <button
            key={key}
            type="button"
            onClick={onClick}
            className={`border-border-light bg-surface-primary hover:bg-surface-hover group flex items-start gap-3 rounded-xl border p-3.5 text-left shadow-xs transition-all hover:border-amber-500/45 hover:shadow-md ${topAccent}`}
          >
            <span
              className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${iconTone}`}
            >
              <Icon className="size-4" aria-hidden="true" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="text-text-primary block text-sm font-semibold leading-snug">
                {title}
              </span>
              <span className="text-text-secondary mt-0.5 block text-xs leading-relaxed">
                {subtitle}
              </span>
            </span>
          </button>
        ))}
      </div>
      <div
        className="border-border-light bg-surface-primary/90 mt-3 rounded-xl border p-3 shadow-xs"
        data-testid="profession-playbooks"
      >
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <span className="text-text-secondary inline-flex items-center gap-1.5 text-[11px] font-semibold tracking-wide uppercase">
            <Briefcase className="size-3.5 text-amber-600" aria-hidden="true" />
            Playbooks 1-Clique por Profissão
          </span>
          <div className="flex flex-wrap gap-1" role="tablist" aria-label="Áreas profissionais">
            {PROFESSION_PLAYBOOKS.map((grp) => {
              const selected = grp.id === currentGroup.id;
              return (
                <button
                  key={grp.id}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  onClick={() => setActivePlaybook(grp.id)}
                  className={`rounded-lg px-2 py-1 text-[11px] font-medium transition-colors ${
                    selected
                      ? 'bg-[#0B1736] text-amber-300 shadow-xs'
                      : 'text-text-secondary hover:bg-surface-hover hover:text-text-primary'
                  }`}
                >
                  {grp.label}
                </button>
              );
            })}
          </div>
        </div>
        <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-3">
          {currentGroup.items.map((item) => (
            <button
              key={item.title}
              type="button"
              onClick={() => fillComposer(item.prompt)}
              className="border-border-light bg-surface-primary-alt hover:bg-surface-hover flex items-center gap-1.5 rounded-lg border px-2.5 py-2 text-left text-xs font-medium transition-colors hover:border-amber-500/45"
            >
              <Sparkles className="size-3.5 shrink-0 text-amber-600" aria-hidden="true" />
              <span className="truncate">{item.title}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

const ConversationStarters = () => {
  const { conversation } = useChatContext();
  const agentsMap = useAgentsMapContext();
  const assistantMap = useAssistantsMapContext();
  const { data: endpointsConfig } = useGetEndpointsQuery();
  const { data: startupConfig } = useGetStartupConfig();

  const endpointType = useMemo(() => {
    let ep = conversation?.endpoint ?? '';
    if (ep === EModelEndpoint.azureOpenAI) {
      ep = EModelEndpoint.openAI;
    }
    return getIconEndpoint({
      endpointsConfig,
      iconURL: conversation?.iconURL,
      endpoint: ep,
    });
  }, [conversation?.endpoint, conversation?.iconURL, endpointsConfig]);

  const { data: documentsMap = new Map() } = useGetAssistantDocsQuery(endpointType, {
    select: (data) => new Map(data.map((dbA) => [dbA.assistant_id, dbA])),
  });

  const { entity, isAgent } = getEntity({
    endpoint: endpointType,
    agentsMap,
    assistantMap,
    agent_id: conversation?.agent_id,
    assistant_id: conversation?.assistant_id,
  });

  const modelSpec = useMemo(
    () => getModelSpec({ specName: conversation?.spec, startupConfig }),
    [conversation?.spec, startupConfig],
  );

  const conversation_starters = useMemo(() => {
    if (entity?.conversation_starters?.length) {
      return entity.conversation_starters;
    }

    if (modelSpec?.conversation_starters?.length) {
      return modelSpec.conversation_starters;
    }

    if (isAgent) {
      return [];
    }

    return documentsMap.get(entity?.id ?? '')?.conversation_starters ?? [];
  }, [documentsMap, isAgent, entity, modelSpec]);

  const { submitMessage } = useSubmitMessage();
  const sendConversationStarter = useCallback(
    (text: string) => submitMessage({ text }),
    [submitMessage],
  );

  if (conversation_starters.length === 0) {
    return <AegisQuickActions />;
  }

  return <ChatStarters starters={conversation_starters} onSelect={sendConversationStarter} />;
};

export default ConversationStarters;
