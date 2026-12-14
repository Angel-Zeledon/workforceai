/** Root layout of app.mymlflow.com (portal): light mode only, Geist, like mymlflow.com. */
import type { Metadata, Viewport } from 'next';
import '@fontsource-variable/geist';
import './globals.css';

import { PORTAL_URL } from '@/lib/urls';

export const metadata: Metadata = {
  metadataBase: new URL(PORTAL_URL),
  applicationName: 'mymlflow',
  icons: {
    icon: [
      { url: '/brand/mymlflow-icon-32.png', sizes: '32x32', type: 'image/png' },
      { url: '/brand/mymlflow-icon-48.png', sizes: '48x48', type: 'image/png' },
    ],
    apple: { url: '/brand/mymlflow-icon-180.png', sizes: '180x180' },
  },
  manifest: '/site.webmanifest',
  robots: { index: true, follow: true },
};

export const viewport: Viewport = { themeColor: '#0f1e45', width: 'device-width', initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: "if(/^[/]es([/]|$)/.test(location.pathname))document.documentElement.lang='es';",
          }}
        />
      </head>
      <body className="min-h-screen bg-surface text-ink-800 antialiased">{children}</body>
    </html>
  );
}
