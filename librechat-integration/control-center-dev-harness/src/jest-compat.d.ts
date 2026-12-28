import type { vi } from 'vitest';

declare global {
  const jest: typeof vi & {
    requireActual: <T = Record<string, any>>(moduleName: string) => T;
  };
}

export {};
