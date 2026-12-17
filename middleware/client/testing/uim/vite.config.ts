import { defineConfig } from 'vite';
import { fileURLToPath } from 'node:url';
import { connectorFakes } from './harness/fakes.mjs';
export default defineConfig({
  plugins: [connectorFakes()],
  server: {fs: {allow: [fileURLToPath(new URL('../..', import.meta.url))]}},
});
