import { QueryClient } from "@tanstack/react-query";
import { CACHE_POLICY } from "@/lib/cache-policy";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: CACHE_POLICY.operational,
      retry: 1,
    },
  },
});
