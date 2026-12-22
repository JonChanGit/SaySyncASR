import { defineConfig } from 'vite';
import { readFileSync } from 'node:fs';
const backend = Number(process.env.QWEN_ASR_BACKEND_PORT || 8000);
const web = Number(process.env.QWEN_ASR_WEB_PORT || 5173);
const host = process.env.QWEN_ASR_BIND_HOST || '0.0.0.0';
const allowedHosts = (
  process.env.QWEN_ASR_ALLOWED_HOSTS || 'localhost,127.0.0.1'
).split(',');
const https =
  process.env.QWEN_ASR_HTTPS === '1'
    ? {
        cert: readFileSync(process.env.QWEN_ASR_TLS_CERT!),
        key: readFileSync(process.env.QWEN_ASR_TLS_KEY!),
      }
    : undefined;
import type { ProxyOptions } from 'vite';
const proxy: Record<string, ProxyOptions> = {
  '/api': {
    target: `http://127.0.0.1:${backend}`,
    ws: true,
    configure(proxy) {
      // Never forward a client supplied transport marker.
      const mark = (
        out: import('node:http').ClientRequest,
        req: import('node:http').IncomingMessage,
      ) => {
        const local = ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(
          req.socket.remoteAddress || '',
        );
        out.setHeader(
          'x-saysync-transport',
          local ? (https ? 'local-tls' : 'local') : https ? 'tls' : 'lan',
        );
      };
      proxy.on('proxyReq', mark);
      proxy.on('proxyReqWs', mark);
    },
  },
};
export default defineConfig({
  server: { host, port: web, strictPort: true, proxy, https, allowedHosts },
  preview: { host, port: web, strictPort: true, proxy, https, allowedHosts },
  build: { sourcemap: false },
  worker: { format: 'es' },
});
