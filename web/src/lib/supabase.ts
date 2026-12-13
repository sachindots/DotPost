// The one Supabase client. Public URL + anon key only; RLS limits rows to the owner.
import { createClient, type SupabaseClient } from '@supabase/supabase-js';

declare global {
  interface Window {
    DOTPOST_CONFIG?: { supabaseUrl?: string; supabaseAnonKey?: string };
  }
}

function readConfig(): { url: string; key: string } {
  const env = import.meta.env;
  const win = typeof window !== 'undefined' ? window.DOTPOST_CONFIG : undefined;
  return {
    url: (env.VITE_SUPABASE_URL as string | undefined) || win?.supabaseUrl || '',
    key: (env.VITE_SUPABASE_ANON_KEY as string | undefined) || win?.supabaseAnonKey || '',
  };
}

const cfg = readConfig();
export const isConfigured = /^https?:\/\//.test(cfg.url) && cfg.key.length > 0;

export const supabase: SupabaseClient = createClient(
  isConfigured ? cfg.url : 'http://localhost.invalid',
  isConfigured ? cfg.key : 'missing',
  {
    auth: {
      flowType: 'pkce',
      persistSession: true,
      autoRefreshToken: isConfigured,
      detectSessionInUrl: isConfigured,
    },
  },
);

export async function signInWithGoogle(): Promise<void> {
  const { error } = await supabase.auth.signInWithOAuth({
    provider: 'google',
    options: { redirectTo: window.location.href.split('#')[0] },
  });
  if (error) throw error;
}

export async function signOut(): Promise<void> {
  await supabase.auth.signOut();
}

/** Drops ?code=... left by the sign-in redirect, keeping the page and hash. */
export function cleanAuthParams(): void {
  const url = new URL(window.location.href);
  if (!url.searchParams.has('code') && !url.searchParams.has('error')) return;
  url.searchParams.delete('code');
  url.searchParams.delete('error');
  url.searchParams.delete('error_description');
  url.searchParams.delete('error_code');
  window.history.replaceState(window.history.state, '', url.toString());
}
