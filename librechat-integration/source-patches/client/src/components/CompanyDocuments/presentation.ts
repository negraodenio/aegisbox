import { CompanyApiError } from './api';

/** Estados vêm do servidor; não inferimos «pronto» de um upload que terminou. */
export function documentStatus(status: string) {
  switch (status) {
    case 'queued':
    case 'queue':
    case 'pending':
    case 'uploaded':
      return { label: 'Na fila', busy: true, error: false };
    case 'processing':
    case 'indexing':
    case 'retrying':
      return { label: 'Processando', busy: true, error: false };
    case 'ready':
      return { label: 'Pronto para consulta', busy: false, error: false };
    case 'error':
      return { label: 'Erro no processamento', busy: false, error: true };
    case 'deleting':
      return { label: 'Excluindo', busy: true, error: false };
    default:
      return { label: 'Estado indisponível', busy: false, error: false };
  }
}

export function libraryError(error: unknown) {
  if (error instanceof CompanyApiError) {
    switch (error.status) {
      case 401:
        return 'Sua sessão expirou. Entre novamente pelo LibreChat.';
      case 403:
        return 'Você não tem permissão para esta ação. As permissões serão atualizadas.';
      case 404:
        return 'O documento ou a biblioteca não está disponível. Atualize a lista.';
      case 413:
        return 'O arquivo excede o limite de tamanho permitido.';
      case 415:
      case 422:
        return 'Formato ou conteúdo inválido. Use TXT, MD ou PDF com texto selecionável.';
      case 429:
        return 'Muitas solicitações. Aguarde um momento e tente novamente.';
    }
  }
  return 'Não foi possível concluir a solicitação. Verifique sua conexão e tente novamente.';
}

export function fileSize(bytes: number) {
  return bytes < 1024 * 1024
    ? `${new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 }).format(bytes / 1024)} KB`
    : `${new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 }).format(bytes / (1024 * 1024))} MB`;
}

export function updatedDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? 'Data indisponível'
    : new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' }).format(date);
}

const CLASSIFICATION_LABELS: Record<string, string> = {
  OFICIAL_PT_UE: 'Oficial PT/UE',
  REFERENCIA_INTERNA: 'Modelo Interno',
  REVISAO_LICENCA: 'Revisão de Licença',
};

const SECTOR_LABELS: Record<string, string> = {
  '01_LEGAL_AND_JURISPRUDENCE': 'Jurídico & Jurisprudência',
  '02_HEALTH_AND_MEDICINE': 'Saúde & Medicina',
  '03_PHARMACEUTICALS_AND_MEDICAL_DEVICES': 'Farmacêutica & Dispositivos',
  '04_CYBERSECURITY_AND_INFORMATION_SECURITY': 'Cibersegurança',
  '05_AI_DATA_PRIVACY_AND_DIGITAL_GOVERNANCE': 'IA & Privacidade',
  '06_FINANCE_BANKING_AND_CAPITAL_MARKETS': 'Finanças & Banca',
  '07_INSURANCE_AND_PENSIONS': 'Seguros & Pensões',
  '08_ACCOUNTING_TAX_AND_AUDIT': 'Fiscal & Auditoria',
  '09_PUBLIC_PROCUREMENT_AND_CONTRACTING': 'Contratação Pública',
  '10_LABOUR_HR_AND_OCCUPATIONAL_SAFETY': 'Trabalho & RH',
  '20_TOURISM_HOSPITALITY_AND_CULTURE': 'Turismo & Cultura',
  '21_PUBLIC_ADMINISTRATION_AND_OPEN_DATA': 'Administração Pública',
  '22_SOCIAL_SERVICES_AND_HUMAN_RIGHTS': 'Social & Direitos',
  '24_TELECOM_MEDIA_AND_DIGITAL_INFRASTRUCTURE': 'Telecomunicações',
  '90_CROSS_SECTOR_TEMPLATES_AND_BEST_PRACTICES': 'Modelos & Boas Práticas',
};

export function humanizeClassification(raw?: string | null): string {
  if (!raw) return '';
  return CLASSIFICATION_LABELS[raw] ?? raw.replace(/_/g, ' ').toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
}

export function humanizeSector(raw?: string | null): string {
  if (!raw) return '';
  if (SECTOR_LABELS[raw]) return SECTOR_LABELS[raw];
  return raw
    .replace(/^[0-9]+_/, '')
    .replace(/_/g, ' ')
    .toLowerCase()
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Vocabulário da integração em português, partilhado pela página e pela entrada. */
export const libraryCopy = {
  title: 'Documentos da empresa',
  subtitle: 'Valide compliance, crie minutas em Word e consulte a sua base documental.',
  intro:
    'Consulte a legislação oficial PT/UE, partilhe políticas corporativas e adicione os seus próprios documentos num único espaço privado.',
  ask: 'Perguntar aos documentos',
  tryAgain: 'Tentar novamente',
  loadingAccess: 'Carregando acesso à biblioteca…',
  reader:
    'Pode usar todas as ferramentas de IA, validação, criação e os seus documentos privados. Apenas administradores carregam documentos corporativos e gerem utilizadores.',
  personalHint:
    'Os seus documentos individuais ficam privados na sua conta e complementam a base corporativa nas suas consultas.',
  scopeCorporate: 'Base Corporativa',
  scopePersonal: 'Meus Documentos',
  scopeReference: 'Base Legal PT/UE',
  badgeCorporate: 'Corporativo',
  badgePersonal: 'Meu documento',
  badgeReference: 'Base Legal PT/UE',
  uploadTitle: 'Enviar documentos',
  uploadHelp: (files: number, maxMB: number) =>
    `Arraste arquivos aqui ou selecione até ${files} arquivos TXT, MD ou PDF, com no máximo ${maxMB} MB cada. PDFs devem conter texto selecionável; imagens digitalizadas não são aceitas.`,
  files: 'Arquivos',
  refresh: 'Atualizar',
  loadingDocuments: 'Carregando documentos…',
  missingSource: 'O documento desta fonte não está disponível na biblioteca atual.',
  empty: 'Nenhum documento disponível',
  metadata: (size: string, date: string) => `${size} · Atualizado em ${date}`,
  download: 'Baixar',
  retry: 'Reprocessar',
  deleteQuestion: 'Excluir documento?',
  deleteHelp: (name: string) =>
    `O arquivo “${name}” será removido da biblioteca e deixará de ser usado em novas consultas. Esta ação não pode ser desfeita.`,
  cancel: 'Cancelar',
};
