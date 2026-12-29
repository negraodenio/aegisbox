import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { RecoilRoot } from 'recoil';
import { render, screen } from '@testing-library/react';
import MarkdownBlocks from '~/components/Chat/Messages/Content/MarkdownBlocks';
import {
  getRemarkPlugins,
  getRehypePlugins,
  getMarkdownComponents,
} from '~/components/Chat/Messages/Content/markdownConfig';
import {
  getLoadedRehypeModules,
  loadRehypeModules,
} from '~/components/Chat/Messages/Content/rehype';
import { MessageContext } from '~/Providers';

const mockSampleXychartSvg = [
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 700 500" width="700" height="500">',
  '<g class="bar-plot">',
  '<rect x="0" y="0" width="700" height="500" fill="#ffffff" />',
  '<rect x="180" y="250" width="80" height="180" fill="#2563eb" />',
  '<rect x="380" y="70" width="80" height="360" fill="#2563eb" />',
  '<text x="350" y="30">Quantidade (unid.) por Categoria</text>',
  '<text x="220" y="460">Alfa</text>',
  '<text x="420" y="460">Beta</text>',
  '</g>',
  '</svg>',
].join('');

jest.mock('~/hooks', () => ({
  useLocalize:
    () =>
    (key: string): string =>
      key,
  useDebouncedMermaid: () => ({
    svg: mockSampleXychartSvg,
    isLoading: false,
    error: undefined,
  }),
}));

jest.mock('~/components/Messages/Content/CodeBlock', () => ({
  __esModule: true,
  default: ({ lang, codeChildren }: { lang: string; codeChildren: React.ReactNode }) => (
    <pre data-testid="raw-code-block" data-lang={lang}>
      <code>{codeChildren}</code>
    </pre>
  ),
}));

beforeAll(() => loadRehypeModules());

describe('Phase 8 — Mermaid xychart-beta visual bar chart rendering', () => {
  let createObjectURLMock: jest.Mock;
  let revokeObjectURLMock: jest.Mock;
  let origCreate: typeof URL.createObjectURL | undefined;
  let origRevoke: typeof URL.revokeObjectURL | undefined;

  beforeEach(() => {
    origCreate = URL.createObjectURL;
    origRevoke = URL.revokeObjectURL;
    createObjectURLMock = jest.fn(() => 'blob:phase8-xychart-svg');
    revokeObjectURLMock = jest.fn();
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      value: createObjectURLMock,
    });
    Object.defineProperty(URL, 'revokeObjectURL', {
      configurable: true,
      value: revokeObjectURLMock,
    });
  });

  afterEach(() => {
    if (origCreate) {
      Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: origCreate });
    }
    if (origRevoke) {
      Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: origRevoke });
    }
  });

  it('renders charts.py xychart-beta markdown as a visual SVG blob image, not raw code text', () => {
    const markdown = [
      '### Gráfico de barras',
      '',
      'Tabela simples recuperada; confirme a fonte.',
      '',
      'Fonte do gráfico: [1] teste\\_\\[sintético\\].md.',
      '',
      '```mermaid',
      'xychart-beta',
      '    title "Quantidade (unid.) por Categoria"',
      '    x-axis "Categoria" ["Alfa", "Beta"]',
      '    y-axis "Quantidade (unid.)" 0 --> 20',
      '    bar [10, 20]',
      '```',
      '',
      '**Dados exatos da tabela recuperada (alternativa acessível):**',
      '',
      '| Categoria | Quantidade (unid.) |',
      '| --- | --- |',
      '| Alfa | 10 |',
      '| Beta | 20 |',
    ].join('\n');

    render(
      <RecoilRoot>
        <MemoryRouter initialEntries={['/c/new']}>
          <MessageContext.Provider
            value={{
              messageId: 'msg-phase8',
              partIndex: 0,
              isExpanded: false,
            } as any}
          >
            <MarkdownBlocks
              content={markdown}
              streaming={false}
              remarkPlugins={getRemarkPlugins()}
              rehypePlugins={getRehypePlugins(getLoadedRehypeModules())}
              components={getMarkdownComponents()}
            />
          </MessageContext.Provider>
        </MemoryRouter>
      </RecoilRoot>,
    );

    const img = screen.getByAltText('com_ui_mermaid_diagram') as HTMLImageElement;
    expect(img).toBeInTheDocument();
    expect(img.getAttribute('src')).toBe('blob:phase8-xychart-svg');
    // useSvgProcessing fits 700x500 inside default 700px container minus 32px padding -> 668px width
    expect(img.style.width).toBe('668px');
    expect(parseFloat(img.style.height)).toBeCloseTo((500 * 668) / 700, 1);
    expect(screen.queryByTestId('raw-code-block')).not.toBeInTheDocument();

    expect(createObjectURLMock).toHaveBeenCalledTimes(1);
    const blobArg = createObjectURLMock.mock.calls[0][0] as Blob;
    expect(blobArg).toBeInstanceOf(Blob);
    expect(blobArg.type).toBe('image/svg+xml');

    expect(screen.getByText(/Fonte do gráfico:/i)).toBeInTheDocument();
    expect(screen.getByText('Alfa')).toBeInTheDocument();
    expect(screen.getByText('Beta')).toBeInTheDocument();
  });
});
