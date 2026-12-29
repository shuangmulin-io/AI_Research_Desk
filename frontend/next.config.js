/** @type {import('next').NextConfig} */
const isProd = process.env.NODE_ENV === "production";
const configuredApiUrl = process.env.NEXT_PUBLIC_API_URL || "";
let extraConnectOrigin = "";
try {
  if (configuredApiUrl) {
    extraConnectOrigin = new URL(configuredApiUrl).origin;
  }
} catch {
  extraConnectOrigin = "";
}
const connectOrigins = Array.from(
  new Set(
    ["'self'", "http://127.0.0.1:8000", "http://localhost:8000", extraConnectOrigin].filter(
      Boolean
    )
  )
).join(" ");
const scriptSrc = isProd
  ? "script-src 'self' 'unsafe-inline'"
  : "script-src 'self' 'unsafe-inline' 'unsafe-eval'";

const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
          {
            key: "Content-Security-Policy",
            value:
              `default-src 'self'; ${scriptSrc}; style-src 'self' 'unsafe-inline'; connect-src ${connectOrigins}; font-src 'self'; img-src 'self' data: blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'`,
          },
        ],
      },
    ];
  },
};

module.exports = nextConfig;
