/**
 * Root layout for pycaret.org.
 *
 * Sets up the typography (Geist + Geist Mono via @fontsource-variable, self-hosted),
 * meta tags, and the persistent header / footer that wrap every page
 * (landing, docs, reference, blog).
 */
import type { Metadata } from 'next';
import '@fontsource-variable/geist';
import '@fontsource-variable/geist-mono';
import './globals.css';
import { SiteHeader } from '@/components/SiteHeader';
import { SiteFooter } from '@/components/SiteFooter';

export const metadata: Metadata = {
  metadataBase: new URL('https://pycaret.org'),
  title: {
    default: 'PyCaret Studio — machine learning, built visually',
    template: '%s · PyCaret',
  },
  description:
    'PyCaret Studio is an open-source, self-hosted visual machine learning platform. Connect a dataset, decide how every column is transformed, train any algorithm you want — and compare, version and export the results. No code required.',
  keywords: [
    'pycaret',
    'machine learning',
    'automl',
    'python',
    'data science',
    'low-code',
    'visual machine learning',
    'no-code',
    'self-hosted',
    'mlops',
  ],
  authors: [{ name: 'PyCaret contributors', url: 'https://github.com/pycaret/pycaret' }],
  creator: 'Moez Ali',
  openGraph: {
    // OG image comes from the file-based `app/opengraph-image.tsx`
    // convention; Next.js prerenders it to PNG at build time and
    // wires the og:image / twitter:image meta tags automatically.
    type: 'website',
    locale: 'en_US',
    url: 'https://pycaret.org',
    siteName: 'PyCaret',
    title: 'PyCaret Studio — machine learning, built visually',
    description:
      'Open-source, self-hosted visual machine learning platform. Connect a dataset, decide how every column is transformed, train any algorithm you want — and compare, version and export the results. No code required.',
  },
  twitter: {
    card: 'summary_large_image',
    title: 'PyCaret Studio',
    description: 'Machine learning, built visually.',
  },
  icons: {
    icon: { url: '/favicon.svg', type: 'image/svg+xml' },
  },
  alternates: {
    canonical: '/',
  },
  robots: {
    index: true,
    follow: true,
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen flex flex-col bg-white text-ink-800 antialiased">
        <SiteHeader />
        <main className="flex-1">{children}</main>
        <SiteFooter />
      </body>
    </html>
  );
}
