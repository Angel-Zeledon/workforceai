import { describe, expect, it, vi } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';

const access = vi.fn();
vi.mock('@/api/endpoints', () => ({
  projectMembersApi: { access: (...a: unknown[]) => access(...a) },
}));

import { useProjectAccess } from './useProjectAccess';

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

describe('useProjectAccess', () => {
  it('fails closed while the role loads: no edit, no manage, loading', async () => {
    access.mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useProjectAccess('p1'), { wrapper });
    expect(result.current).toMatchObject({ canEdit: false, canManage: false, loading: true });
  });

  it('is loading (and cannot edit) while the project id is not known yet', () => {
    const { result } = renderHook(() => useProjectAccess(undefined), { wrapper });
    expect(result.current).toMatchObject({ canEdit: false, loading: true });
  });

  it('grants what the API granted once loaded', async () => {
    access.mockResolvedValue({ can_edit: true, can_manage: false });
    const { result } = renderHook(() => useProjectAccess('p1'), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current).toMatchObject({ canEdit: true, canManage: false });
  });

  it('stays closed for viewers', async () => {
    access.mockResolvedValue({ can_edit: false, can_manage: false });
    const { result } = renderHook(() => useProjectAccess('p1'), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.canEdit).toBe(false);
  });

  it('stays closed, and stops loading, when the role cannot be fetched', async () => {
    access.mockRejectedValue(new Error('403'));
    const { result } = renderHook(() => useProjectAccess('p1'), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current).toMatchObject({ canEdit: false, canManage: false });
  });
});
