import type { NextConfig } from "next";

const apiBaseUrl =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";

let apiOrigin = "http://127.0.0.1:8000";
try {
  apiOrigin = new URL(apiBaseUrl).origin;
} catch {
  apiOrigin = "http://127.0.0.1:8000";
}

const isDev = process.env.NODE_ENV === "development";

const embedCsp = [
  "default-src 'self'",
  isDev
    ? "script-src 'self' 'unsafe-inline' 'unsafe-eval'"
    : "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  `connect-src 'self' ${apiOrigin}`,
  "img-src 'self' data:",
  "font-src 'self' data:",
  "frame-ancestors *",
].join("; ");

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async headers() {
    return [
      {
        source: "/embed",
        headers: [
          {
            key: "Content-Security-Policy",
            value: embedCsp,
          },
        ],
      },
    ];
  },
};

export default nextConfig;
