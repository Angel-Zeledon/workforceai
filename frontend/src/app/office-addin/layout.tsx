import type { Metadata } from "next";

// The task panes of the Microsoft 365 add-ins (Word, Excel, PowerPoint, Outlook). Never indexed; they are opened by Office inside its own
// frame (the headers that allow it are in next.config.mjs and deploy/vps/caddy/workforceai.caddy).
export const metadata: Metadata = {
  title: "mymlflow Office",
  robots: { index: false, follow: false, nocache: true },
  referrer: "no-referrer",
};

export default function AddinLayout({ children }: { children: React.ReactNode }) {
  return <div className="min-h-screen bg-white">{children}</div>;
}
