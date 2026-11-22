/**
 * ONVO Pay's payment frame in a dialog on Usage & plan (ported from StockAI).
 *
 * What runs here is ONVO's own widget: `sdk.onvopay.com/sdk.js` renders a
 * cross-origin iframe and the card is typed into THAT frame — this component
 * never sees a card field.
 *
 * The widget's onSuccess is not the payment being confirmed. It only tells
 * us to ask the API, which reads the subscription from ONVO and applies what
 * ONVO says (`POST .../billing/onvo/confirm`). ONVO can take a moment to flip
 * the subscription to active, so the ask repeats a few times; if it is still
 * not active the payer is told it is being confirmed (the webhook and the
 * periodic sync catch up), never told "done" on the widget's word.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Loader2, ShieldCheck } from 'lucide-react';
import { billingApi } from '@/api/endpoints';
import type { OnvoCheckout } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';

interface OnvoWidget {
  render: (selector: string) => unknown;
}
interface OnvoSdk {
  pay: (opts: {
    publicKey: string;
    paymentType: 'subscription';
    subscriptionId: string;
    customerId: string;
    locale: 'es' | 'en';
    onSuccess: (data: unknown) => void;
    onError: (data: unknown) => void;
  }) => OnvoWidget;
}
declare global {
  interface Window {
    onvo?: OnvoSdk;
  }
}

const SDK_ORIGIN = 'https://sdk.onvopay.com/';
const CONTAINER_ID = 'onvo-pay-frame';
const CONFIRM_TRIES = 6;
const CONFIRM_EVERY_MS = 2000;
const LOAD_TIMEOUT_MS = 20_000;

type Phase = 'loading' | 'ready' | 'load_failed' | 'confirming' | 'declined';

/** Load ONVO's SDK once per page, and only ever from ONVO's own origin. */
function loadOnvoSdk(src: string): Promise<OnvoSdk> {
  if (!src.startsWith(SDK_ORIGIN)) return Promise.reject(new Error('unexpected sdk origin'));
  if (window.onvo) return Promise.resolve(window.onvo);
  return new Promise((resolve, reject) => {
    let script = document.querySelector<HTMLScriptElement>(`script[src="${src}"]`);
    if (!script) {
      script = document.createElement('script');
      script.src = src;
      script.async = true;
      document.head.appendChild(script);
    }
    const timer = window.setTimeout(() => reject(new Error('sdk timeout')), LOAD_TIMEOUT_MS);
    script.addEventListener(
      'load',
      () => {
        window.clearTimeout(timer);
        if (window.onvo) resolve(window.onvo);
        else reject(new Error('sdk loaded without onvo'));
      },
      { once: true },
    );
    script.addEventListener(
      'error',
      () => {
        window.clearTimeout(timer);
        // Let a retry insert a fresh tag instead of waiting on a dead one.
        script?.remove();
        reject(new Error('sdk failed to load'));
      },
      { once: true },
    );
  });
}

export function OnvoPayDialog({
  workspaceId,
  checkout,
  onClose,
  onDone,
}: {
  workspaceId: string;
  checkout: OnvoCheckout;
  onClose: () => void;
  /** Called after the confirm attempts; `active` says whether the plan is on. */
  onDone: (active: boolean) => void;
}) {
  const { t, i18n } = useTranslation('settings');
  const [phase, setPhase] = useState<Phase>('loading');
  const [attempt, setAttempt] = useState(0);
  const closed = useRef(false);
  const locale = (i18n.resolvedLanguage ?? i18n.language ?? 'en').startsWith('es') ? 'es' : 'en';

  const confirm = useCallback(async () => {
    setPhase('confirming');
    let active = false;
    for (let i = 0; i < CONFIRM_TRIES && !closed.current; i++) {
      try {
        const res = await billingApi.onvoConfirm(workspaceId, checkout.subscription_id);
        if (res.plan === checkout.plan && res.plan_status === 'active') {
          active = true;
          break;
        }
      } catch {
        // ONVO or the API unreachable for a moment: the webhook and the
        // periodic sync still confirm it. Keep trying a little, then hand over.
      }
      await new Promise((r) => setTimeout(r, CONFIRM_EVERY_MS));
    }
    if (!closed.current) onDone(active);
  }, [workspaceId, checkout.subscription_id, checkout.plan, onDone]);

  useEffect(() => {
    let cancelled = false;
    setPhase('loading');
    loadOnvoSdk(checkout.sdk_url)
      .then((sdk) => {
        if (cancelled) return;
        setPhase('ready');
        // Rendered once the container is on screen (phase 'ready').
        window.setTimeout(() => {
          if (cancelled) return;
          try {
            sdk
              .pay({
                publicKey: checkout.public_key,
                paymentType: 'subscription',
                subscriptionId: checkout.subscription_id,
                customerId: checkout.customer_id,
                locale,
                onSuccess: () => {
                  void confirm();
                },
                // ONVO shows its own reason inside its frame and lets the
                // payer try another card; we only say nothing was charged.
                onError: () => {
                  if (!cancelled) setPhase('declined');
                },
              })
              .render(`#${CONTAINER_ID}`);
          } catch {
            if (!cancelled) setPhase('load_failed');
          }
        }, 0);
      })
      .catch(() => {
        if (!cancelled) setPhase('load_failed');
      });
    return () => {
      cancelled = true;
    };
  }, [checkout, locale, confirm, attempt]);

  const close = useCallback(() => {
    if (phase === 'confirming') return;
    closed.current = true;
    onClose();
  }, [phase, onClose]);

  const showFrame = phase === 'ready' || phase === 'declined' || phase === 'confirming';

  return (
    <Dialog open onClose={close} title={t('usagePlan.onvo.title')} description={t('usagePlan.onvo.subtitle')}>
      <div className="space-y-3">
        {checkout.mode === 'test' ? (
          <p
            role="note"
            className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100"
          >
            {t('usagePlan.onvo.testMode')}
          </p>
        ) : null}

        {phase === 'loading' ? (
          <div role="status" className="flex items-center gap-2 py-6 text-sm text-ink-500 dark:text-ink-400">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
            {t('usagePlan.onvo.loading')}
          </div>
        ) : null}

        {phase === 'load_failed' ? (
          <div role="alert" className="space-y-2.5 py-2">
            <p className="text-sm text-danger-700 dark:text-danger-400">{t('usagePlan.onvo.loadFailed')}</p>
            <Button onClick={() => setAttempt((a) => a + 1)}>{t('usagePlan.onvo.retry')}</Button>
          </div>
        ) : null}

        {phase === 'declined' ? (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {t('usagePlan.onvo.declined')}
          </p>
        ) : null}

        {phase === 'confirming' ? (
          <div
            role="status"
            aria-live="polite"
            className="flex items-center gap-2 text-sm text-ink-800 dark:text-ink-100"
          >
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
            {t('usagePlan.onvo.confirming')}
          </div>
        ) : null}

        {/* ONVO's iframe mounts here; kept mounted while confirming so the
            widget's own success state stays visible. */}
        <div id={CONTAINER_ID} data-testid="onvo-frame" className={showFrame ? 'block' : 'hidden'} />

        <p className="flex items-start gap-1.5 text-xs text-ink-500 dark:text-ink-400">
          <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
          <span>{t('usagePlan.onvo.secureNote')}</span>
        </p>
      </div>
    </Dialog>
  );
}
