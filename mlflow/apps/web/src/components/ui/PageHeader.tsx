import { useContext, type ComponentType, type ReactNode } from 'react';
import { QueryClientContext } from '@tanstack/react-query';
import { Link, useInRouterContext, type To } from 'react-router-dom';
import { Button } from '@/components/ui/Button';
import { buttonClass, type ButtonVariant } from '@/components/ui/buttonStyles';
import { OverflowMenu, type MenuEntry } from '@/components/ui/OverflowMenu';
import { useIsDesktop } from '@/hooks/useMediaQuery';
import { Breadcrumbs } from '@/nav/Breadcrumbs';
import { useBreadcrumbHost } from '@/nav/useBreadcrumbs';

/** A header button: `onClick`, `to` (renders a link) or `menu` (opens a menu). */
export interface HeaderAction {
  label: string;
  icon?: ComponentType<{ className?: string }>;
  onClick?: () => void;
  to?: To;
  /** Turns the button into a menu button ("New" -> pipeline / wizard). */
  menu?: readonly MenuEntry[];
  disabled?: boolean;
  /** Tooltip, e.g. why the action is disabled. */
  title?: string;
}

export interface PageHeaderProps {
  title: ReactNode;
  /** Heading level: 2 when the block sits inside another page. */
  level?: 1 | 2;
  /** Status pill next to the title (`<StatusPill>` / `.pill`). */
  status?: ReactNode;
  /** Meta line under the title: links to parent objects, counts, dates. */
  meta?: ReactNode;
  /** The one blue primary action (spec 2.4). */
  primary?: HeaderAction;
  /** At most 2 secondary actions; extras go to the overflow. Under md they fold into it. */
  secondary?: readonly HeaderAction[];
  /** Everything else, in the "..." menu. Destructive items go last, in red. */
  overflow?: readonly MenuEntry[];
  /** Tab bar row under the meta line (`<Tabs {...useUrlTab(...).tabsProps} />`). */
  tabs?: ReactNode;
  /** Legacy (v1): one-line description; prefer `meta`. */
  subtitle?: ReactNode;
  /** Legacy (v1): free-form actions; prefer `primary` / `secondary` / `overflow`. */
  actions?: ReactNode;
  /** Legacy (v1): hand-rolled trail. v2 pages leave it out; the registry builds it. */
  breadcrumb?: ReactNode;
  className?: string;
}

const MAX_SECONDARY = 2;

function toMenuEntries(a: HeaderAction): MenuEntry[] {
  if (a.menu) return [{ type: 'heading', label: a.label }, ...a.menu, { type: 'separator' }];
  return [{ label: a.label, icon: a.icon, onSelect: a.onClick, to: a.to, disabled: a.disabled }];
}

function ActionButton({ action, variant }: { action: HeaderAction; variant: ButtonVariant }) {
  if (action.menu) {
    return <OverflowMenu items={action.menu} label={action.label} icon={action.icon} variant={variant} />;
  }
  if (action.to && !action.disabled) {
    const Icon = action.icon;
    return (
      <Link to={action.to} title={action.title} className={buttonClass(variant)}>
        {Icon ? <Icon className="h-4 w-4 shrink-0" /> : null}
        {action.label}
      </Link>
    );
  }
  return (
    <Button
      variant={variant}
      icon={action.icon}
      onClick={action.onClick}
      disabled={action.disabled}
      title={action.title}
    >
      {action.label}
    </Button>
  );
}

/** Renders the registry trail inline until the shell hosts it (`<BreadcrumbHost>`). */
function InlineBreadcrumbs() {
  const hosted = useBreadcrumbHost();
  const inRouter = useInRouterContext();
  const queryClient = useContext(QueryClientContext);
  if (hosted || !inRouter || !queryClient) return null;
  return <Breadcrumbs />;
}

/**
 * Page header (spec 2.4): title + status, meta line, one primary action, up
 * to two secondary actions and a "..." overflow, then an optional tab row.
 * The breadcrumb comes from the route registry; v1 props still work.
 */
export function PageHeader({
  title,
  level = 1,
  status,
  meta,
  primary,
  secondary = [],
  overflow = [],
  tabs,
  subtitle,
  actions,
  breadcrumb,
  className = '',
}: PageHeaderProps) {
  const desktop = useIsDesktop();
  const isV2 =
    primary !== undefined ||
    secondary.length > 0 ||
    overflow.length > 0 ||
    status !== undefined ||
    meta !== undefined ||
    tabs !== undefined;

  if (import.meta.env.DEV && secondary.length > MAX_SECONDARY) {
    console.warn(`PageHeader: ${secondary.length} secondary actions; only ${MAX_SECONDARY} are shown, the rest move to the overflow.`);
  }
  const shown = desktop ? secondary.slice(0, MAX_SECONDARY) : [];
  const folded = desktop ? secondary.slice(MAX_SECONDARY) : secondary;
  const menu: MenuEntry[] = [...folded.flatMap(toMenuEntries), ...(folded.length && overflow.length ? [{ type: 'separator' } as const] : []), ...overflow];
  const hasActions = actions !== undefined || primary !== undefined || shown.length > 0 || menu.length > 0;
  const sub = meta ?? subtitle;
  const Heading = level === 2 ? 'h2' : 'h1';

  return (
    <header className={`space-y-1.5 ${className}`}>
      {breadcrumb !== undefined ? (
        breadcrumb ? <div className="text-xs text-ink-500">{breadcrumb}</div> : null
      ) : isV2 ? (
        <InlineBreadcrumbs />
      ) : null}
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-[1_1_280px]">
          <div className="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1">
            <Heading className="h-page min-w-0 truncate">{title}</Heading>
            {status ?? null}
          </div>
          {sub ? (
            <div className="mt-0.5 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-sm text-ink-500 dark:text-ink-400">
              {sub}
            </div>
          ) : null}
        </div>
        {hasActions ? (
          <div className="flex flex-wrap items-center gap-2">
            {actions}
            {shown.map((a) => (
              <ActionButton key={a.label} action={a} variant="secondary" />
            ))}
            {/* Together: the "..." menu never wraps to a row of its own. */}
            {primary || menu.length ? (
              <span className="inline-flex items-center gap-2">
                {primary ? <ActionButton action={primary} variant="primary" /> : null}
                {menu.length ? <OverflowMenu items={menu} /> : null}
              </span>
            ) : null}
          </div>
        ) : null}
      </div>
      {tabs ? <div className="pt-2">{tabs}</div> : null}
    </header>
  );
}
