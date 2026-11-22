/**
 * Root layout for learning.mlflow.es (light mode only, like mlflow.es).
 * One layout serves both locales; the inline script sets <html lang="es">
 * on /es/ pages and lesson bodies also carry their own lang attribute.
 */
import type { Metadata, Viewport } from 'next';
import '@fontsource-variable/geist';
import '@fontsource-variable/geist-mono';
import 'katex/dist/katex.min.css';
import './globals.css';

import { LearnFooter, LearnHeader } from '@/components/LearnChrome';
import { LEARN_URL } from '@/lib/urls';

export const metadata: Metadata = {
  metadataBase: new URL(LEARN_URL),
  title: { default: 'Mlflow Learning: Machine learning, explained', template: '%s · Mlflow Learning' },
  description:
    'Lessons on machine learning theory and the craft of data science: data, features, algorithms, evaluation, tuning, time series and MLOps, each linked to the screen in mlflow where you can practise it.',
  applicationName: 'mlflow learning',
  openGraph: { type: 'website', siteName: 'Mlflow Learning', url: LEARN_URL, locale: 'en_US' },
  twitter: { card: 'summary_large_image' },
  icons: {
    icon: [
      { url: '/favicon.svg', type: 'image/svg+xml' },
      { url: '/brand/favicon-32.png', sizes: '32x32', type: 'image/png' },
      { url: '/favicon.ico', sizes: '48x48' },
    ],
    apple: { url: '/brand/apple-touch-icon.png', sizes: '180x180' },
  },
  manifest: '/site.webmanifest',
  robots: { index: true, follow: true },
};

export const viewport: Viewport = { themeColor: '#0f1e45' };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: "if(location.pathname.indexOf('/es/')===0||location.pathname==='/es')document.documentElement.lang='es';",
          }}
        />
      </head>
      <body className="flex min-h-screen flex-col bg-surface text-ink-800 antialiased">
        <LearnHeader />
        <main className="flex-1">{children}</main>
        <LearnFooter />
      </body>
    </html>
  );
}
