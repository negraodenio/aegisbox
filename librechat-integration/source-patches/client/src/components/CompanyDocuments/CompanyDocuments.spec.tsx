import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { companyApi } from './api';
import CompanyDocuments from './index';
import { SetConvoContext } from '~/Providers/SetConvoContext';
import CompanyDocumentsEntry from './Entry';

const mockNewConversation = jest.fn();
const mockLibrary = jest.fn();
const mockEndpoints = jest.fn();
const mockAuth = jest.fn();
jest.mock('~/hooks', () => ({ useAuthContext: () => mockAuth() }));
jest.mock('~/hooks/useNewConvo', () => () => ({ newConversation: mockNewConversation }));
jest.mock('~/data-provider', () => ({ useGetEndpointsQuery: () => mockEndpoints() }));
jest.mock('./useLibrary', () => ({ __esModule: true, default: (id: string) => mockLibrary(id) }));
jest.mock('~/utils', () => ({ cn: (...values: unknown[]) => values.filter(Boolean).join(' ') }));
jest.mock('~/hooks/Nav/useDrawerViewport', () => () => false);
jest.mock('~/components/Chat/Menus/OpenSidebar', () => () => null);
jest.mock('librechat-data-provider', () => ({
  EModelEndpoint: { custom: 'custom' },
  request: { authenticatedFetch: jest.fn() },
}));
jest.mock('@librechat/client', () => {
  const React = jest.requireActual('react');
  const Button = React.forwardRef(
    ({ asChild, children, variant: _variant, size: _size, ...props }: any, ref: any) =>
      asChild ? (
        React.cloneElement(children, { ...props, ref })
      ) : (
        <button {...props} ref={ref}>
          {children}
        </button>
      ),
  );
  return {
    Button,
    Spinner: () => <span aria-hidden="true" />,
    TooltipAnchor: ({ render }: any) => render,
    OGDialog: ({ children }: any) => <div role="dialog">{children}</div>,
    OGDialogContent: ({ children }: any) => <div>{children}</div>,
    OGDialogHeader: ({ children }: any) => <div>{children}</div>,
    OGDialogTitle: ({ children }: any) => <h2>{children}</h2>,
  };
});
const mutation = () => ({
  isLoading: false,
  isError: false,
  mutate: jest.fn(),
  reset: jest.fn(),
  variables: undefined,
});
const document = {
  id: '11111111-1111-4111-8111-111111111111',
  name: 'Contrato.txt',
  size: 8,
  status: 'ready',
  created_at: '2026-01-01',
  updated_at: '2026-01-01',
};
let state: any;

const initializationRef = { current: false };

function renderPage(path = '/company-documents') {
  return render(
    <SetConvoContext.Provider value={initializationRef}>
      <MemoryRouter initialEntries={[path]}>
        <CompanyDocuments />
      </MemoryRouter>
    </SetConvoContext.Provider>,
  );
}

beforeEach(() => {
  initializationRef.current = false;
  mockAuth.mockReturnValue({ isAuthenticated: true, user: { id: 'user-one' } });
  mockEndpoints.mockReturnValue({ isSuccess: true, data: { 'Talk to Data': { type: 'custom' } } });
  state = {
    access: { isSuccess: true, data: { can_manage: false, company_name: 'Empresa' } },
    documents: {
      isSuccess: true,
      data: { documents: [document], total: 1, max_file_mb: 10 },
      refetch: jest.fn(),
    },
    upload: mutation(),
    retry: mutation(),
    remove: mutation(),
    download: mutation(),
  };
  mockLibrary.mockImplementation(() => state);
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
    configurable: true,
    value: jest.fn(),
  });
});

describe('Native company library page', () => {
  it('opens an official NEW conversation with the exact endpoint/model selected in template and preset', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: 'Perguntar aos documentos' }));
    const selection = {
      endpoint: 'Talk to Data',
      endpointType: 'custom',
      model: 'cliente-dados:4b',
    };
    expect(mockNewConversation).toHaveBeenCalledWith({ template: selection, preset: selection });
    expect(mockNewConversation).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('marks the shared initialization ref before navigating from a fresh source link', () => {
    renderPage(`/company-documents?document=${document.id}`);
    expect(initializationRef.current).toBe(false);
    // ChatRoute reads this same ref; a false value would initialize again with
    // the default/general preset even after the explicit Talk to Data selection.
    mockNewConversation.mockImplementationOnce(() => {
      expect(initializationRef.current).toBe(true);
    });
    fireEvent.click(screen.getByRole('button', { name: 'Perguntar aos documentos' }));
    expect(initializationRef.current).toBe(true);
    expect(mockNewConversation).toHaveBeenCalledTimes(1);
  });

  it('disables the chat action with a useful message when the custom endpoint is absent', () => {
    mockEndpoints.mockReturnValue({ isSuccess: true, data: {} });
    renderPage();
    expect(screen.getByRole('button', { name: 'Perguntar aos documentos' })).toBeDisabled();
    expect(
      screen.getByText(/não está configurado como endpoint personalizado/),
    ).toBeInTheDocument();
    expect(mockNewConversation).not.toHaveBeenCalled();
    expect(initializationRef.current).toBe(false);
  });

  it('allows readers to download but never presents admin controls', () => {
    renderPage();
    expect(screen.queryByRole('button', { name: 'Selecionar arquivos' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Excluir/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Baixar Contrato.txt' }));
    expect(state.download.mutate).toHaveBeenCalledWith(document);
  });

  it('uses only /me can_manage, not the user role, to enable management and confirms deletion', () => {
    mockAuth.mockReturnValue({ isAuthenticated: true, user: { id: 'user-one', role: 'ADMIN' } });
    state.access.data.can_manage = true;
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: 'Excluir Contrato.txt' }));
    expect(state.remove.mutate).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar exclusão' }));
    expect(state.remove.mutate).toHaveBeenCalledWith(
      document.id,
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
  });

  it('validates dropped files before invoking the upload mutation', () => {
    state.access.data.can_manage = true;
    renderPage();
    const zone = screen.getByText('Enviar documentos').parentElement!;
    fireEvent.drop(zone, { dataTransfer: { files: [new File(['bad'], 'program.exe')] } });
    expect(state.upload.mutate).not.toHaveBeenCalled();
    expect(screen.getByRole('alert')).toHaveTextContent('Use apenas arquivos TXT, MD ou PDF');
    const files = [new File(['text'], 'notes.md')];
    fireEvent.drop(zone, { dataTransfer: { files } });
    expect(state.upload.mutate).toHaveBeenCalledWith(
      files,
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
  });

  it('accepts native source links, highlights an authorized row and never loads a document by arbitrary query id', () => {
    renderPage(`/company-documents?document=${document.id}`);
    const row = screen.getByText('Contrato.txt').closest('li');
    expect(row).toHaveAttribute('data-document-id', document.id);
    expect(row).toHaveClass('ring-2');
    expect(row).toHaveFocus();
    expect(mockLibrary).toHaveBeenCalledWith('user-one');
  });

  it('does not mount private data when LibreChat is logged out', () => {
    mockAuth.mockReturnValue({ isAuthenticated: false, user: undefined });
    renderPage();
    expect(mockLibrary).not.toHaveBeenCalled();
    expect(screen.queryByText('Contrato.txt')).not.toBeInTheDocument();
  });

  it.each([
    ['queued', 'Na fila'],
    ['processing', 'Processando'],
    ['ready', 'Pronto para consulta'],
    ['error', 'Erro no processamento'],
    ['deleting', 'Excluindo'],
  ])('renders server status %s honestly', (status, label) => {
    state.documents.data.documents = [{ ...document, status }];
    renderPage();
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it('allows ordinary users with can_upload_personal to upload personal docs and manage only own docs', () => {
    state.access.data = {
      can_manage: false,
      can_upload_personal: true,
      company_name: 'Empresa',
    };
    state.documents.data = {
      documents: [
        { ...document, id: 'corp-1', name: 'Politica.txt', scope: 'corporate', is_owner: false },
        { ...document, id: 'pers-1', name: 'NotaAntiga.txt', scope: 'personal', is_owner: true },
      ],
      total: 2,
      corporate_total: 1,
      personal_total: 1,
      max_file_mb: 10,
    };
    renderPage();

    expect(
      screen.queryByRole('button', { name: /Base Corporativa \(toda a empresa\)/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Excluir Politica.txt' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Excluir NotaAntiga.txt' })).toBeInTheDocument();

    const zone = screen.getByText('Enviar documentos').parentElement!;
    const files = [new File(['complemento'], 'complemento.txt')];
    fireEvent.drop(zone, { dataTransfer: { files } });
    expect(state.upload.mutate).toHaveBeenCalledWith(
      { files, scope: 'personal' },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
  });

  it('filters documents by corporate and personal scope tabs', () => {
    state.documents.data = {
      documents: [
        { ...document, id: 'corp-1', name: 'Politica.txt', scope: 'corporate', is_owner: false },
        { ...document, id: 'pers-1', name: 'NotaAntiga.txt', scope: 'personal', is_owner: true },
      ],
      total: 2,
      corporate_total: 1,
      personal_total: 1,
      max_file_mb: 10,
    };
    renderPage();
    expect(screen.getByText('Politica.txt')).toBeInTheDocument();
    expect(screen.getByText('NotaAntiga.txt')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Meus Documentos (1)' }));
    expect(screen.queryByText('Politica.txt')).not.toBeInTheDocument();
    expect(screen.getByText('NotaAntiga.txt')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Base Corporativa (1)' }));
    expect(screen.getByText('Politica.txt')).toBeInTheDocument();
    expect(screen.queryByText('NotaAntiga.txt')).not.toBeInTheDocument();
  });

  it('displays Base Legal PT/UE reference layer read-only for ordinary users and supports filtering', () => {
    state.access.data = {
      can_manage: false,
      can_upload_personal: true,
      company_name: 'Empresa',
    };
    state.documents.data = {
      documents: [
        { ...document, id: 'corp-1', name: 'Politica.txt', scope: 'corporate', is_owner: false },
        { ...document, id: 'pers-1', name: 'NotaAntiga.txt', scope: 'personal', is_owner: true },
        {
          ...document,
          id: 'ref-1',
          name: 'CNCS_NIS2.pdf',
          scope: 'reference',
          is_owner: false,
          sector: '04_CYBERSECURITY',
          classification: 'OFICIAL_PT_UE',
        },
      ],
      total: 3,
      corporate_total: 1,
      personal_total: 1,
      reference_total: 1,
      max_file_mb: 10,
    };
    renderPage();

    expect(screen.getByText('CNCS_NIS2.pdf')).toBeInTheDocument();
    expect(screen.getByText('Oficial PT/UE')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Excluir CNCS_NIS2.pdf' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Baixar CNCS_NIS2.pdf' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Base Legal PT/UE (1)' }));
    expect(screen.getByText('CNCS_NIS2.pdf')).toBeInTheDocument();
    expect(screen.queryByText('Politica.txt')).not.toBeInTheDocument();
    expect(screen.queryByText('NotaAntiga.txt')).not.toBeInTheDocument();
  });

  it('offers Validar Compliance, Criar Documento and Comparar to ordinary (non-admin) users', async () => {
    const spy = jest.spyOn(companyApi, 'templates').mockResolvedValueOnce({
      templates: [
        {
          id: 'contrato_prestacao_servicos_pt',
          title: 'Contrato de Serviços PT',
          category: 'Contratos',
          description: 'Minuta PT/UE',
          default_frameworks: ['RGPD'],
          recommended_for: 'Fornecedores',
        },
      ],
      frameworks: [{ id: 'RGPD', name: 'RGPD & Lei n.º 58/2019', authority: 'CNPD' }],
      disclaimer: 'Aviso',
    });
    state.access.data = { can_manage: false, can_upload_personal: true, company_name: 'Empresa' };
    renderPage();
    expect(screen.getByRole('button', { name: 'Validar compliance Contrato.txt' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Criar Documento' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Comparar' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Criar Documento' }));
    expect(screen.getByText('Criar Documento com Compliance')).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole('option', { name: 'Contrato de Serviços PT' })).toBeInTheDocument(),
    );
    spy.mockRestore();
  });

  it('does not offer validation for documents that are not ready', () => {
    state.documents.data.documents = [{ ...document, status: 'queued' }];
    renderPage();
    expect(screen.queryByRole('button', { name: /Validar compliance/ })).not.toBeInTheDocument();
  });
});

function Location() {
  const { pathname } = useLocation();
  return <output>{pathname}</output>;
}

describe('Left sidebar destination', () => {
  it.each(['row', 'icon'] as const)(
    'uses native Link navigation for %s layout and closes the mobile drawer through callback',
    (layout) => {
      const close = jest.fn();
      render(
        <MemoryRouter initialEntries={['/c/new']}>
          <CompanyDocumentsEntry layout={layout} onNavigate={close} />
          <Location />
        </MemoryRouter>,
      );
      const link = screen.getByRole('link', { name: 'Documentos da empresa' });
      expect(link).toHaveAttribute('href', '/company-documents');
      fireEvent.click(link);
      expect(screen.getByText('/company-documents')).toBeInTheDocument();
      expect(link).toHaveAttribute('aria-current', 'page');
      expect(close).toHaveBeenCalledTimes(1);
    },
  );
});
