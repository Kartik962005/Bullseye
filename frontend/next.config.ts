import type { NextConfig } from "next";

import { STOCKS } from "./app/stocks";

const nextConfig: NextConfig = {
  // Dev-only. The server binds 0.0.0.0, so it is reachable as 127.0.0.1 and via
  // the LAN IP, but Next only trusts `localhost` by default and blocks
  // /_next/webpack-hmr from any other origin. That kills HMR and reload-loops
  // the page, which looks like a broken or stale build rather than a config
  // block. Listing the other origins we actually browse from avoids that.
  allowedDevOrigins: ['127.0.0.1', '192.168.137.1'],
  poweredByHeader: false,
  // A build may wait for the small backend, which can be busy or starting: lib/server/tonight.ts.
  staticPageGenerationTimeout: 240,
  // Baseline security headers on every response. Vercel already redirects
  // http to https; HSTS tells browsers never to try plain http again.
  async headers() {
    return [
      {
        source: '/:path*',
        headers: [
          { key: 'Strict-Transport-Security', value: 'max-age=63072000; includeSubDomains' },
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'X-Frame-Options', value: 'DENY' },
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
          { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=(), payment=()' },
        ],
      },
    ];
  },
  async redirects() {
    return [
      // Links from before a share had a page of its own.
      { source: '/', has: [{ type: 'query', key: 'ticker', value: '(?<ticker>[A-Za-z0-9.&^=-]+)' }], destination: '/stock/:ticker', permanent: true },
      // Companies that changed their code.
      ...STOCKS.flatMap(({ was, ticker }) => (was ? [{ source: `/stock/:old(${was}|${was}\\.NS)`, destination: `/stock/${ticker}`, permanent: true }] : [])),
    ];
  },
};

export default nextConfig;
