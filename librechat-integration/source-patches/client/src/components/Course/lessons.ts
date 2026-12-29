export interface CourseLesson {
  id: string;
  number: string;
  slug: string;
  file: string;
  title: string;
  shortTitle: string;
  duration: string;
  level: 'Essencial' | 'Produtividade' | 'Avançado' | 'Governança';
  audience: string;
  objective: string;
}

export const COURSE_STORAGE_KEY = 'aegisbox_course_progress_v1';

export const COURSE_LESSONS: CourseLesson[] = [
  {
    id: '01-fundamentos-soberania',
    number: '01',
    slug: 'fundamentos-soberania',
    file: '/assets/aegisbox/curso/01-fundamentos-soberania.md',
    title: 'O Seu ChatGPT Privado e Soberano (100% Local)',
    shortTitle: 'ChatGPT Privado & Modelos',
    duration: '5 min',
    level: 'Essencial',
    audience: 'Todos os colaboradores',
    objective:
      'Compreender a arquitetura local sem nuvem externa, os ícones da barra lateral e os tiers AMALIA-9B (Q4_K_M / Q5_K_M / Q8_0) + offload iGPU.',
  },
  {
    id: '02-chat-documentos-empresa',
    number: '02',
    slug: 'chat-documentos-empresa',
    file: '/assets/aegisbox/curso/02-chat-documentos-empresa.md',
    title: 'Produtividade no Chat & Playbooks de 1 Clique',
    shortTitle: 'Chat & Playbooks',
    duration: '6 min',
    level: 'Essencial',
    audience: 'Advocacia, Compliance, Direção e RH',
    objective:
      'Usar os 4 cartões rápidos da Home e os 12 prompts profissionais de 1 clique com precisão e velocidade em CPU.',
  },
  {
    id: '03-biblioteca-pessoal-corporativa',
    number: '03',
    slug: 'biblioteca-pessoal-corporativa',
    file: '/assets/aegisbox/curso/03-biblioteca-pessoal-corporativa.md',
    title: 'Raio-X, Validação PT/UE & Parecer Redline (.DOCX)',
    shortTitle: 'Raio-X & Redline .DOCX',
    duration: '7 min',
    level: 'Essencial',
    audience: 'Equipas jurídicas e utilizadores avançados',
    objective:
      'Combinar Meus Documentos com Base Corporativa, correr Raio-X instantâneo, validar compliance PT/UE (0-100) e exportar Parecer Redline .DOCX.',
  },
  {
    id: '04-estudio-e-comparacao-docx',
    number: '04',
    slug: 'estudio-e-comparacao-docx',
    file: '/assets/aegisbox/curso/04-estudio-e-comparacao-docx.md',
    title: 'Estúdio Documental: Criar, Editar e Comparar (.DOCX)',
    shortTitle: 'Estúdio & Comparar .DOCX',
    duration: '6 min',
    level: 'Produtividade',
    audience: 'Advocacia, Compliance e Operações',
    objective:
      'Gerar minutas a partir dos 6 templates PT/UE pré-validados, editar no navegador, gravar e exportar comparações de versões em Word.',
  },
  {
    id: '05-rag-fontes-e-anti-alucinacao',
    number: '05',
    slug: 'rag-fontes-e-anti-alucinacao',
    file: '/assets/aegisbox/curso/05-rag-fontes-e-anti-alucinacao.md',
    title: 'RAG Soberano, Provas Documentais & Anti-Alucinação',
    shortTitle: 'RAG & Anti-Alucinação',
    duration: '6 min',
    level: 'Produtividade',
    audience: 'Todos os utilizadores de documentos',
    objective:
      'Entender a pesquisa híbrida em 3 camadas, conferir Documentos consultados, a Verificação automática de fontes e defesa contra prompt injection.',
  },
  {
    id: '06-prompts-e-marcadores',
    number: '06',
    slug: 'prompts-e-marcadores',
    file: '/assets/aegisbox/curso/06-prompts-e-marcadores.md',
    title: 'Rotina Avançada: Prompts, Projetos e Marcadores',
    shortTitle: 'Prompts & Marcadores',
    duration: '5 min',
    level: 'Produtividade',
    audience: 'Todos os colaboradores',
    objective:
      'Padronizar checklists na biblioteca de Prompts, organizar processos em Projects e guardar cláusulas ou pareceres com Marcadores.',
  },
  {
    id: '07-inteligencia-documental-conformidade',
    number: '07',
    slug: 'inteligencia-documental-conformidade',
    file: '/assets/aegisbox/curso/07-inteligencia-documental-conformidade.md',
    title: 'Centro de Controlo, ROI, Grafo & Conformidade',
    shortTitle: 'Controlo, ROI & Grafo',
    duration: '7 min',
    level: 'Avançado',
    audience: 'Responsáveis de Compliance e Gestores',
    objective:
      'Operar o Centro de Controlo, o cartão de ROI, perfis da Ingestão Adaptativa, revisão humana e o Grafo de Conhecimento GraphRAG.',
  },
  {
    id: '08-seguranca-e-administracao',
    number: '08',
    slug: 'seguranca-e-administracao',
    file: '/assets/aegisbox/curso/08-seguranca-e-administracao.md',
    title: 'Segurança, Permissões, Appliance Linux & Admin',
    shortTitle: 'Segurança & Linux',
    duration: '6 min',
    level: 'Governança',
    audience: 'Administradores e Direção',
    objective:
      'Aplicar a matriz USER vs. ADMIN, confirmar isolamento multi-tenant RLS, gerir registo fechado, Caddy HTTPS, watchdog systemd e 32 GB RAM.',
  },
];
