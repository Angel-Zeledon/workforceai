/**
 * Two small notices, top of the screen (the bottom belongs to the tab bar and
 * the cookie notice): "new version available - reload" and the install prompt.
 * Install is offered only to signed-in people, never inside the installed app,
 * and a "Not now" is remembered for 30 days.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Download, RefreshCw, X } from 'lucide-react';
import { useAuthStore } from '@/state/auth';
import {
  applyUpdate,
  installSnoozed,
  isIosSafari,
  isStandalone,
  promptInstall,
  snoozeInstall,
  usePwaStore,
} from '@/pwa/pwaStore';

const CARD =
  'pointer-events-auto flex items-start gap-3 rounded-xl border border-[#ececef] bg-white p-3.5 shadow-soft-3 dark:border-ink-800 dark:bg-ink-900';
const BTN =
  'inline-flex min-h-[44px] items-center justify-center rounded-lg px-3.5 text-[13px] font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 md:min-h-9';

export function PwaPrompts() {
  const { t } = useTranslation();
  const signedIn = useAuthStore((s) => !!s.user);
  const waiting = usePwaStore((s) => s.waiting);
  const installEvent = usePwaStore((s) => s.installEvent);
  const installed = usePwaStore((s) => s.installed);
  const [updateHidden, setUpdateHidden] = useState(false);
  const [installHidden, setInstallHidden] = useState(false);

  const showUpdate = !!waiting && !updateHidden;
  const ios = isIosSafari();
  const canInstall =
    signedIn && !installed && !installHidden && !isStandalone() && !installSnoozed() && (!!installEvent || ios);

  if (!showUpdate && !canInstall) return null;

  return (
    <div
      role="region"
      aria-label={t('pwa.regionLabel')}
      className="pointer-events-none fixed inset-x-3 top-3 z-[60] flex flex-col gap-2 pt-[env(safe-area-inset-top)] md:inset-x-auto md:right-4 md:top-4 md:w-[380px]"
    >
      {showUpdate && (
        <div className={CARD} role="status">
          <RefreshCw size={18} className="mt-0.5 shrink-0 text-accent-600" aria-hidden />
          <div className="min-w-0 flex-1">
            <p className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{t('pwa.updateTitle')}</p>
            <p className="mt-0.5 text-[13px] text-ink-600 dark:text-ink-300">{t('pwa.updateBody')}</p>
            <div className="mt-2.5 flex gap-2">
              <button type="button" onClick={applyUpdate} className={`${BTN} bg-accent-600 text-white hover:bg-accent-700`}>
                {t('pwa.reload')}
              </button>
              <button
                type="button"
                onClick={() => setUpdateHidden(true)}
                className={`${BTN} text-ink-600 hover:bg-ink-100 dark:text-ink-300 dark:hover:bg-ink-800`}
              >
                {t('pwa.later')}
              </button>
            </div>
          </div>
        </div>
      )}
      {canInstall && (
        <div className={CARD} role="status">
          <Download size={18} className="mt-0.5 shrink-0 text-accent-600" aria-hidden />
          <div className="min-w-0 flex-1">
            <p className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{t('pwa.installTitle')}</p>
            <p className="mt-0.5 text-[13px] text-ink-600 dark:text-ink-300">
              {installEvent ? t('pwa.installBody') : t('pwa.iosBody')}
            </p>
            <div className="mt-2.5 flex gap-2">
              {installEvent && (
                <button
                  type="button"
                  onClick={() => void promptInstall().then(() => setInstallHidden(true))}
                  className={`${BTN} bg-accent-600 text-white hover:bg-accent-700`}
                >
                  {t('pwa.install')}
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  snoozeInstall();
                  setInstallHidden(true);
                }}
                className={`${BTN} text-ink-600 hover:bg-ink-100 dark:text-ink-300 dark:hover:bg-ink-800`}
              >
                {t('pwa.notNow')}
              </button>
            </div>
          </div>
          <button
            type="button"
            aria-label={t('actions.close')}
            onClick={() => {
              snoozeInstall();
              setInstallHidden(true);
            }}
            className="-mr-1 -mt-1 inline-flex h-11 w-11 items-center justify-center rounded-md text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800 md:h-8 md:w-8"
          >
            <X size={16} aria-hidden />
          </button>
        </div>
      )}
    </div>
  );
}
