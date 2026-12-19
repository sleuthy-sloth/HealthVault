/** @type {import('next').NextConfig} */

// Same-origin API proxy: the browser talks only to this Next server, which
// forwards /api/* to the loopback Hub. `tailscale serve` then only needs to
// expose the UI port, and the frontend needs no build-time API URL.
// HUB_ORIGIN is read when Next loads this config (defaults to the local Hub);
// it is only needed if the Hub listens somewhere other than 127.0.0.1:8000.
const HUB_ORIGIN = (process.env.HUB_ORIGIN || "http://127.0.0.1:8000").replace(/\/$/, "");

const nextConfig = {
  reactStrictMode: true,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${HUB_ORIGIN}/api/:path*` }];
  },
};

export default nextConfig;
