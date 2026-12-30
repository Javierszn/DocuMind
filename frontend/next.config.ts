import type { NextConfig } from "next";

const backend = (process.env.BACKEND_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

const config: NextConfig = {
  output: process.env.DOCUMIND_STANDALONE === "1" ? "standalone" : undefined,
  poweredByHeader: false,
  experimental: { proxyClientMaxBodySize: "16mb" },
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${backend}/api/:path*` },
      { source: "/health", destination: `${backend}/health` },
    ];
  },
};

export default config;
