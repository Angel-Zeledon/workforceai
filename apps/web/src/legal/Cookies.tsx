import { LegalPage, type LegalSection } from '@/legal/LegalPage';

/** Every browser-storage key the web app uses. Keep in sync with the code. */
const STORAGE_KEYS: {
  key: string;
  purpose: string;
  lifetime: string;
}[] = [
  {
    key: 'pycaret.refresh_token',
    purpose: 'Keeps you signed in across page reloads (session refresh token).',
    lifetime: 'Until you sign out, the token expires, or you clear site data.',
  },
  {
    key: 'pycaret-ui-prefs',
    purpose:
      'Remembers your theme (light, dark, system) and sidebar collapse choice.',
    lifetime: 'Persistent until you clear site data.',
  },
  {
    key: 'pycaret-nav-closed-groups',
    purpose: 'Remembers which sidebar groups you collapsed.',
    lifetime: 'Persistent until you clear site data.',
  },
  {
    key: 'pycaret.getStarted.dismissed.<workspace id>',
    purpose:
      'Remembers that you dismissed the Get started checklist in a workspace.',
    lifetime: 'Persistent until you clear site data.',
  },
  {
    key: 'pycaret.cookieNotice.dismissed',
    purpose: 'Remembers that you dismissed the storage notice.',
    lifetime: 'Persistent until you clear site data.',
  },
];

const sections: LegalSection[] = [
  {
    id: 'summary',
    title: 'Summary',
    body: (
      <p>
        This app does not set cookies and does not use any tracking, analytics
        or advertising technology. It stores a few small items in your browser's
        localStorage, all of which are strictly necessary to keep you signed in
        or to remember your preferences. [Operator name] operates this instance;
        contact [Contact email].
      </p>
    ),
  },
  {
    id: 'storage',
    title: 'What is stored',
    body: (
      <div className="overflow-x-auto rounded-lg border border-[#ececef] dark:border-ink-800">
        <table className="w-full text-left text-xs">
          <thead className="bg-ink-50 text-ink-500 dark:bg-ink-900">
            <tr>
              <th className="px-3 py-2 font-medium">Key (localStorage)</th>
              <th className="px-3 py-2 font-medium">Purpose</th>
              <th className="px-3 py-2 font-medium">Lifetime</th>
            </tr>
          </thead>
          <tbody>
            {STORAGE_KEYS.map((k) => (
              <tr
                key={k.key}
                className="border-t border-[#ececef] align-top dark:border-ink-800"
              >
                <td className="px-3 py-2 font-mono">{k.key}</td>
                <td className="px-3 py-2">{k.purpose}</td>
                <td className="px-3 py-2">{k.lifetime}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    ),
  },
  {
    id: 'third-parties',
    title: 'Third parties',
    body: (
      <p>
        No third-party cookies or storage are set. Fonts are served from this
        app itself, not from an external font service.
      </p>
    ),
  },
  {
    id: 'clearing',
    title: 'How to clear it',
    body: (
      <p>
        Sign out to remove the sign-in token. To remove everything, clear site
        data for this website in your browser settings (usually under Privacy,
        Site settings, or Storage). You will be signed out and your preferences
        reset. Because these items are essential, no consent is required, but
        you can still dismiss the notice.
      </p>
    ),
  },
  {
    id: 'contact',
    title: 'Contact',
    body: <p>[Contact email]. Jurisdiction: [Jurisdiction].</p>,
  },
];

export function Cookies() {
  return <LegalPage title="Cookie Policy" sections={sections} />;
}
