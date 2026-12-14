// Security headers of the public client portal (/portal, B13, docs/architecture/client-portal.md): never indexed,
// never framed, no referrer, and a CSP that only allows this origin (plus the API origin when it is absolute).
// Next.js inlines its bootstrap scripts, so script-src needs 'unsafe-inline' (no nonce middleware here); dev also
// needs 'unsafe-eval' and the HMR websocket.
function portalCsp() {
  const dev = process.env.NODE_ENV !== "production";
  const connect = ["'self'"];
  try {
    const api = process.env.NEXT_PUBLIC_API_URL;
    if (api && /^https?:\/\//.test(api)) connect.push(new URL(api).origin);
  } catch { /* relative or malformed: same origin only */ }
  if (dev) connect.push("ws:", "wss:");
  return [
    "default-src 'self'",
    `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' blob: data:",
    "font-src 'self'",
    `connect-src ${connect.join(" ")}`,
    "worker-src 'self'",
    "manifest-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
  ].join("; ");
}

const portalHeaders = [
  { key: "X-Robots-Tag", value: "noindex, nofollow, noarchive" },
  { key: "Referrer-Policy", value: "no-referrer" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Content-Security-Policy", value: portalCsp() },
];

// The task panes of the Microsoft 365 add-ins (/office-addin/*) are opened by Office inside its own frame, so they cannot forbid framing like
// the rest of the app; they only accept the Office hosts as parents. They load Office.js from Microsoft and talk to our own API only.
function addinCsp() {
  const dev = process.env.NODE_ENV !== "production";
  const connect = ["'self'"];
  try {
    const api = process.env.NEXT_PUBLIC_API_URL;
    if (api && /^https?:\/\//.test(api)) connect.push(new URL(api).origin);
  } catch { /* relative or malformed: same origin only */ }
  if (dev) connect.push("ws:", "wss:");
  const office = ["https://appsforoffice.microsoft.com", "https://*.office.com", "https://*.office365.com", "https://*.officeapps.live.com", "https://*.microsoft.com", "https://*.sharepoint.com", "https://outlook.live.com", "https://*.outlook.com", "https://*.cloud.microsoft", "https://*.microsoftonline.com"];
  return [
    "default-src 'self'",
    `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""} https://appsforoffice.microsoft.com`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' blob: data:",
    "font-src 'self'",
    `connect-src ${connect.join(" ")}`,
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    `frame-ancestors ${office.join(" ")}`,
  ].join("; ");
}

const addinHeaders = [
  { key: "X-Robots-Tag", value: "noindex, nofollow, noarchive" },
  { key: "Referrer-Policy", value: "no-referrer" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Content-Security-Policy", value: addinCsp() },
];

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  reactStrictMode: false,
  transpilePackages: ["three"],
  // Permite un directorio de build aparte (p. ej. `NEXT_DIST_DIR=.next-dev next dev`) sin pisar el de otros procesos.
  ...(process.env.NEXT_DIST_DIR ? { distDir: process.env.NEXT_DIST_DIR } : {}),
  async headers() {
    return [
      { source: "/portal", headers: portalHeaders },
      { source: "/portal/:path*", headers: portalHeaders },
      { source: "/office-addin/:path*", headers: addinHeaders },
    ];
  },
};
export default nextConfig;
