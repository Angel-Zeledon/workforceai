import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import "./globals.css";
import { PwaRegister } from "@/components/PwaRegister";
import { LangSync } from "@/components/LangSync";

// Tipografías empaquetadas localmente (sin depender de red en build/Docker).
const inter = localFont({
  src: [
    { path: "./fonts/Inter-Regular.woff2", weight: "400" },
    { path: "./fonts/Inter-Medium.woff2", weight: "500" },
    { path: "./fonts/Inter-SemiBold.woff2", weight: "600" },
    { path: "./fonts/Inter-Bold.woff2", weight: "700" },
  ],
  variable: "--font-sans",
  display: "swap",
});
const mono = localFont({
  src: [
    { path: "./fonts/JetBrainsMono-Regular.woff2", weight: "400" },
    { path: "./fonts/JetBrainsMono-Medium.woff2", weight: "500" },
  ],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "mymlflow Office",
  description: "Oficina virtual 3D con empleados de IA",
  manifest: "/manifest.webmanifest",
  icons: { icon: [{ url: "/favicon.ico?v=3", sizes: "any" }, { url: "/icon.svg?v=3", type: "image/svg+xml" }, { url: "/favicon-32.png?v=3", sizes: "32x32", type: "image/png" }], apple: "/apple-touch-icon.png?v=3" },
  appleWebApp: { capable: true, title: "mymlflow Office", statusBarStyle: "default" },
};

export const viewport: Viewport = { themeColor: "#0B1F3A", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="es" className={`${inter.variable} ${mono.variable}`}>
      <body className="font-sans">{children}<PwaRegister /><LangSync /></body>
    </html>
  );
}
