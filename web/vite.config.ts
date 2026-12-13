/// <reference types="vitest/config" />
import { defineConfig, loadEnv, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import { writeFileSync } from 'node:fs';
import { resolve } from 'node:path';

// Writes config.js (window.DOTPOST_CONFIG) from the VITE_ env vars.
// The short-link page (public/l/index.html) reads it; the app may too.
// Only the public Supabase URL and anon key ever go in it.
function configJs(env: Record<string, string>): string {
  const cfg = {
    supabaseUrl: env.VITE_SUPABASE_URL ?? '',
    supabaseAnonKey: env.VITE_SUPABASE_ANON_KEY ?? '',
  };
  return `window.DOTPOST_CONFIG = ${JSON.stringify(cfg)};\n`;
}

function dotpostConfig(env: Record<string, string>): Plugin {
  let outDir = 'dist';
  return {
    name: 'dotpost-config-js',
    configResolved(c) {
      outDir = resolve(c.root, c.build.outDir);
    },
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const path = (req.url ?? '').split('?')[0];
        if (path.endsWith('/config.js')) {
          res.setHeader('Content-Type', 'text/javascript');
          res.end(configJs(env));
          return;
        }
        // Serve the short-link page for /l/ instead of the app's fallback.
        if (path.endsWith('/l/') || path.endsWith('/l')) req.url = '/l/index.html';
        next();
      });
    },
    configurePreviewServer(server) {
      server.middlewares.use((req, _res, next) => {
        const path = (req.url ?? '').split('?')[0];
        if (path.endsWith('/l/') || path.endsWith('/l')) req.url = '/l/index.html';
        next();
      });
    },
    closeBundle() {
      writeFileSync(resolve(outDir, 'config.js'), configJs(env));
    },
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_');
  return {
    base: './',
    plugins: [react(), dotpostConfig(env)],
    test: {
      environment: 'node',
      include: ['src/**/*.test.ts'],
    },
  };
});
