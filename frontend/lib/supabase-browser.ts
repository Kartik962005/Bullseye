import type { SupabaseClient } from '@supabase/supabase-js';

type Shared = Window & { __bullseyeSupabaseClient?: SupabaseClient };
let loading: Promise<SupabaseClient> | null = null;

/** The browser's one Supabase client. The library is loaded when somebody first needs it. */
export async function getSharedSupabaseClient(url: string, key: string): Promise<SupabaseClient | null> {
  if (typeof window === 'undefined') return null;
  const shared = window as Shared;
  if (shared.__bullseyeSupabaseClient) return shared.__bullseyeSupabaseClient;
  loading ??= import('@supabase/supabase-js')
    .then(({ createClient }) => (shared.__bullseyeSupabaseClient ??= createClient(url, key)))
    .catch(error => {
      loading = null; // the next try loads it again
      throw error;
    });
  return loading;
}
