import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import CoursePage from './index';
import CourseEntry from './Entry';
import { COURSE_LESSONS, COURSE_STORAGE_KEY } from './lessons';

const mockAuth = jest.fn();

jest.mock('~/hooks', () => ({ useAuthContext: () => mockAuth() }));
jest.mock('@librechat/client', () => {
  const ReactActual = jest.requireActual('react');
  const Button = ReactActual.forwardRef(
    ({ asChild, children, variant: _v, size: _s, ...props }: any, ref: any) =>
      asChild ? (
        ReactActual.cloneElement(children, { ...props, ref })
      ) : (
        <button {...props} ref={ref}>
          {children}
        </button>
      ),
  );
  return {
    Button,
    Spinner: () => <span aria-hidden="true" data-testid="spinner" />,
    TooltipAnchor: ({ render: node }: any) => node,
  };
});

describe('Course module', () => {
  beforeEach(() => {
    window.localStorage.clear();
    mockAuth.mockReturnValue({ isAuthenticated: true, user: { id: 'u1', role: 'USER' } });
    (global as unknown as { fetch: jest.Mock }).fetch = jest.fn((url: string) => {
      const lesson = COURSE_LESSONS.find((l) => l.file === url);
      const body = lesson
        ? `# ${lesson.title}\n\n| Coluna | Valor |\n|---|---|\n| Motor | amalia-9b |\n\n\`\`\`text\nPrompt de teste ${lesson.number}\n\`\`\`\n`
        : '';
      return Promise.resolve({
        ok: Boolean(lesson),
        status: lesson ? 200 : 404,
        text: () => Promise.resolve(body),
      });
    });
    Object.assign(navigator, {
      clipboard: {
        writeText: jest.fn().mockResolvedValue(undefined),
      },
    });
  });

  test('renders CourseEntry for authenticated users and highlights /curso', () => {
    render(
      <MemoryRouter initialEntries={['/curso']}>
        <CourseEntry layout="row" />
      </MemoryRouter>,
    );
    const link = screen.getByTestId('nav-course-row');
    expect(link).toHaveAttribute('href', '/curso');
    expect(link).toHaveAttribute('aria-current', 'page');
    expect(screen.getByText('Curso')).toBeInTheDocument();
  });

  test('loads lesson 1 Markdown, navigates to lesson 2, copies prompt, and persists completion', async () => {
    render(
      <MemoryRouter initialEntries={['/curso']}>
        <CoursePage />
      </MemoryRouter>,
    );

    await waitFor(() =>
      expect(screen.getByRole('heading', { name: /O Seu ChatGPT Privado e Soberano/i })).toBeInTheDocument(),
    );
    expect(screen.getByText('amalia-9b')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Copiar/i }));
    await waitFor(() =>
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith('Prompt de teste 01'),
    );

    fireEvent.click(screen.getByRole('button', { name: /Marcar módulo como concluído/i }));
    expect(screen.getByText(/Progresso: 1\/8 \(13%\)/i)).toBeInTheDocument();
    expect(JSON.parse(window.localStorage.getItem(COURSE_STORAGE_KEY) || '[]')).toEqual([
      '01-fundamentos-soberania',
    ]);

    expect(screen.getByRole('link', { name: /Documentos/i })).toHaveAttribute('href', '/company-documents');
    expect(screen.getByText('8 módulos')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Próximo módulo/i }));
    await waitFor(() =>
      expect(
        screen.getByRole('heading', { name: /Produtividade no Chat & Playbooks de 1 Clique/i }),
      ).toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole('button', { name: /^Governança$/i }));
    expect(screen.getByText('Segurança & Linux')).toBeInTheDocument();
    expect(screen.queryByText('Chat & Playbooks')).not.toBeInTheDocument();
  });
});
