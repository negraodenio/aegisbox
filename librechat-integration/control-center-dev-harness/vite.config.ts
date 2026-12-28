import path from 'node:path';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

function jestToVitestTransform() {
  return {
    name: 'jest-to-vitest-compat',
    enforce: 'pre' as const,
    transform(code: string, id: string) {
      if (!id.endsWith('.spec.tsx') && !id.endsWith('.spec.ts')) return null;
      const transformed = code
        .replace(/jest\.mock\(([^,]+),\s*\(\)\s*=>/g, 'vi.mock($1, async () =>')
        .replace(/jest\.requireActual\(/g, 'await vi.importActual<typeof import("react")>(')
        .replace(/\bjest\./g, 'vi.');
      return {
        code: transformed,
        map: null,
      };
    },
  };
}

export default defineConfig({
  plugins: [jestToVitestTransform(), react()],
  server: {
    fs: {
      allow: [path.resolve(__dirname, '..')],
    },
  },
  resolve: {
    alias: {
      '~/hooks': path.resolve(__dirname, 'src/shims/hooks.ts'),
      '@librechat/client': path.resolve(__dirname, 'src/shims/librechat-client.tsx'),
      'librechat-data-provider': path.resolve(__dirname, 'src/shims/librechat-data-provider.ts'),
      react: path.resolve(__dirname, 'node_modules/react'),
      'react-dom': path.resolve(__dirname, 'node_modules/react-dom'),
      'react-router-dom': path.resolve(__dirname, 'node_modules/react-router-dom'),
      'lucide-react': path.resolve(__dirname, 'node_modules/lucide-react'),
      '@testing-library/react': path.resolve(__dirname, 'node_modules/@testing-library/react'),
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/setupTests.ts'],
    include: ['../source-patches/client/src/components/ControlCenter/**/*.spec.tsx'],
  },
});
