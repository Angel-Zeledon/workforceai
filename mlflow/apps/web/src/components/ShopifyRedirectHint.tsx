/**
 * The redirect URL an agency enters in its Shopify app, for a client's store.
 *
 * It comes from the server (its public address), never from the browser, so a self-hosted
 * install shows its own host.
 */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { connectionsApi } from '@/api/endpoints';
import { CodeBox } from '@/components/ui/CodeBox';

export function ShopifyRedirectHint() {
  const { t } = useTranslation('settings');
  const setup = useQuery({
    queryKey: ['shopify-setup'],
    queryFn: () => connectionsApi.shopifySetup(),
    staleTime: Infinity,
  });
  if (!setup.data) return null;
  return (
    <div className="text-xs text-ink-500" data-testid="shopify-redirect-hint">
      {setup.data.redirect_uri ? (
        <>
          <p className="mb-1">{t('connections.shopify.redirectHint')}</p>
          <CodeBox raw compact>
            {setup.data.redirect_uri}
          </CodeBox>
        </>
      ) : (
        <p>{t('connections.shopify.noPublicAddress')}</p>
      )}
    </div>
  );
}
