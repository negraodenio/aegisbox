import { afterEach, vi } from 'vitest';
import { cleanup } from '@testing-library/react';

(globalThis as unknown as { jest: typeof vi }).jest = vi;

afterEach(() => {
  cleanup();
});
