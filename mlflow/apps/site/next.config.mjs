/**
 * Next.js config for the mymlflow public site.
 *
 * - Static export so deployment to any CDN (Vercel, Cloudflare Pages,
 *   static hosting) is trivial.
 */
/** @type {import('next').NextConfig} */
const config = {
  reactStrictMode: true,
  output: 'export',
  trailingSlash: true,
  images: {
    unoptimized: true,
  },
  // Next.js 16 promoted typedRoutes from experimental to top-level. We
  // keep it off because the site uses string hrefs that the type-checker can't statically
  // verify.
  typedRoutes: false,
};

export default config;
