/**
 * Next.js config for app.mymlflow.com (transition portal): static export
 * served by nginx, same setup as apps/site and apps/learn.
 */
/** @type {import('next').NextConfig} */
const config = {
  reactStrictMode: true,
  output: 'export',
  trailingSlash: true,
  images: { unoptimized: true },
  typedRoutes: false,
};

export default config;
