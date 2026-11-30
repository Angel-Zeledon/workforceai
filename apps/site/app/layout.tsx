/**
 * Root layout for mymlflow.com.
 *
 * Sets up the typography (Geist + Geist Mono via @fontsource-variable, self-hosted),
 * meta tags, and the persistent header / footer that wrap every page
 * (landing and docs). One root layout serves both locales; the tiny inline
 * script sets <html lang="es"> on /es/ pages (the docs body also carries
 * lang), which keeps a single static 404 page and layout tree.
 */
import type { Metadata, Viewport } from 'next';
import '@fontsource-variable/geist';
import '@fontsource-variable/geist-mono';
import './globals.css';
import { SiteHeader } from '@/components/SiteHeader';
import { SiteFooter } from '@/components/SiteFooter';
import { SITE_URL } from '@/lib/site-url';

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: 'Mymlflow — Machine learning, built visually',
    template: '%s · Mymlflow',
  },
  description:
    'mymlflow is a self-hosted visual machine learning platform. Connect a dataset, decide how every column is transformed, train any algorithm you want, and compare, version and export the results. No code required. Platform license $20,000 USD; contact sales.',
  keywords: [
    'mymlflow',
    'machine learning',
    'automl',
    'data science',
    'low-code',
    'visual machine learning',
    'no-code',
    'self-hosted',
    'mlops',
  ],
  authors: [{ name: 'mymlflow' }],
  creator: 'mymlflow',
  openGraph: {
    // OG image comes from the file-based `app/opengraph-image.tsx`
    // convention; Next.js prerenders it to PNG at build time and
    // wires the og:image / twitter:image meta tags automatically.
    type: 'website',
    locale: 'en_US',
    url: SITE_URL,
    siteName: 'Mymlflow',
    title: 'Mymlflow — Machine learning, built visually',
    description:
      'Self-hosted visual machine learning platform. Platform license $20,000 USD; contact sales.',
  },
  twitter: {
    card: 'summary_large_image',
    title: 'Mymlflow',
    description: 'Machine learning, built visually.',
  },
  icons: {
    icon: [
      { url: '/brand/mymlflow-icon-32.png', sizes: '32x32', type: 'image/png' },
      { url: '/brand/mymlflow-icon-48.png', sizes: '48x48', type: 'image/png' },
      { url: '/brand/mymlflow-icon-180.png', sizes: '180x180', type: 'image/png' },
    ],
    apple: { url: '/brand/mymlflow-icon-180.png', sizes: '180x180' },
  },
  manifest: '/site.webmanifest',
  robots: {
    index: true,
    follow: true,
  },
};

export const viewport: Viewport = { themeColor: '#0f1e45' };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script
          // Static export: one HTML shell per page, lang fixed up before paint.
          dangerouslySetInnerHTML={{
            __html: "if(/^\\/es(\\/|$)/.test(location.pathname))document.documentElement.lang='es';",
          }}
        />
      </head>
      <body className="min-h-screen flex flex-col bg-surface text-ink-800 antialiased">
        <SiteHeader />
        <main className="flex-1">{children}</main>
        <SiteFooter />
      </body>
    </html>
  );
}
