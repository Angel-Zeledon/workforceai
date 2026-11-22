/**
 * Next.js config for learning.mlflow.es: static export served by nginx,
 * same setup as apps/site.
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
