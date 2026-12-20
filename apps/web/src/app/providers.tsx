"use client";

import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import * as React from "react";
import { Toaster } from "sonner";

import { useAuthStore } from "@/lib/auth/store";
import { setApiToken } from "@/lib/api/token";
import type { User } from "@/lib/api/types";

function UnauthorizedBridge() {
  const router = useRouter();
  React.useEffect(() => {
    // apiFetch has already tried to refresh the token and retried the request,
    // so a 401 that reaches this point means the session is over.
    const handler = () => {
      const state = useAuthStore.getState();
      if (state.token || state.user) state.logout();
      router.replace("/login");
    };
    window.addEventListener("chowkidar:unauthorized", handler);
    return () => window.removeEventListener("chowkidar:unauthorized", handler);
  }, [router]);
  return null;
}

/**
 * Drop every cached query when the session ends or another user or role signs
 * in, so the next session never sees the previous one's data.
 */
function SessionCacheBridge() {
  const queryClient = useQueryClient();
  React.useEffect(() => {
    const identity = (user: User | null) => (user ? `${user.id}:${user.role}` : null);
    return useAuthStore.subscribe((state, previous) => {
      const before = identity(previous.user);
      if (before !== null && before !== identity(state.user)) queryClient.clear();
    });
  }, [queryClient]);
  return null;
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = React.useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            refetchOnWindowFocus: false,
            retry: 1,
          },
          mutations: {
            retry: 0,
          },
        },
      }),
  );

  React.useEffect(() => {
    const state = useAuthStore.getState();
    setApiToken(state.token, state.expiresAt);
    if (!state.hydrated) state.setHydrated(true);
    void state.refreshIfNeeded();
  }, []);

  return (
    <QueryClientProvider client={queryClient}>
      <UnauthorizedBridge />
      <SessionCacheBridge />
      {children}
      <Toaster
        theme="dark"
        position="top-right"
        toastOptions={{
          style: {
            background: "#0b1525",
            border: "1px solid #1b2a42",
            color: "#e6edf7",
          },
        }}
      />
    </QueryClientProvider>
  );
}
