export function useAuthContext(): {
  isAuthenticated: boolean;
  user: { id?: string; name?: string; email?: string; role?: string } | null;
} {
  return {
    isAuthenticated: false,
    user: null,
  };
}
