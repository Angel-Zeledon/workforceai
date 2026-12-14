/**
 * Columns step: which recipe is being edited. "Base" is the pipeline's own
 * list of transformations; a variant is a named copy of it that some models
 * can train with instead. The board and the list of steps below show and edit
 * whichever is chosen here.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState, type FormEvent } from 'react';
import { Copy, Pencil, Plus, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { RecipeVariant } from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { MAX_VARIANTS } from './recipes.helpers';

export interface RecipeSwitcherProps {
  variants: RecipeVariant[];
  /** The variant being edited; null is the base. */
  activeId: string | null;
  onSelect: (id: string | null) => void;
  onNew: (name: string) => void;
  onRename: (id: string, name: string) => void;
  onDelete: (id: string) => void;
  /** How many models train with each variant (to warn before deleting). */
  usesOf: (id: string) => number;
  /** Viewers: switching works, changing does not. */
  readOnly?: boolean;
  /** Why switching is not possible right now (an unfinished transformation). */
  lockedReason?: string | null;
}

type Asking = { kind: 'new' } | { kind: 'rename'; id: string } | null;

export function RecipeSwitcher({
  variants,
  activeId,
  onSelect,
  onNew,
  onRename,
  onDelete,
  usesOf,
  readOnly,
  lockedReason,
}: RecipeSwitcherProps) {
  const { t } = useTranslation('studio');
  const [asking, setAsking] = useState<Asking>(null);
  const [name, setName] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);
  const active = variants.find((v) => v.id === activeId) ?? null;
  const locked = !!lockedReason;

  const clean = name.trim();
  const clash = variants.some(
    (v) =>
      v.name.trim().toLowerCase() === clean.toLowerCase() &&
      !(asking?.kind === 'rename' && v.id === asking.id),
  );
  const invalid = clean.length === 0 || clean.length > 64 || clash;

  function ask(next: Asking) {
    if (next?.kind === 'rename') setName(variants.find((v) => v.id === next.id)?.name ?? '');
    else setName(t('recipes.defaultName', { n: variants.length + 1 }));
    setAsking(next);
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    if (invalid || !asking) return;
    if (asking.kind === 'new') onNew(clean);
    else onRename(asking.id, clean);
    setAsking(null);
  }

  const pill = (selected: boolean) =>
    `rounded-full border px-3 py-1 text-[13px] font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 disabled:cursor-not-allowed disabled:opacity-60 ${
      selected
        ? 'border-accent-600 bg-accent-600 text-white'
        : 'border-ink-200 bg-white text-ink-800 hover:border-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100'
    }`;

  return (
    <section
      aria-labelledby="recipe-switcher-title"
      className="rounded-[12px] border border-[#ececef] bg-white p-3.5 dark:border-ink-800 dark:bg-ink-900"
    >
      <div className="flex items-center gap-1.5">
        <h3
          id="recipe-switcher-title"
          className="text-[13.5px] font-semibold text-ink-900 dark:text-ink-50"
        >
          {t('recipes.title')}
        </h3>
        <HelpTip id="studio.recipes" />
      </div>
      <div role="group" aria-label={t('recipes.groupAria')} className="mt-2 flex flex-wrap gap-2">
        <button
          type="button"
          aria-pressed={activeId === null}
          disabled={locked}
          onClick={() => onSelect(null)}
          className={pill(activeId === null)}
        >
          {t('recipes.base')}
        </button>
        {variants.map((v) => (
          <button
            key={v.id}
            type="button"
            aria-pressed={v.id === activeId}
            disabled={locked}
            onClick={() => onSelect(v.id)}
            className={pill(v.id === activeId)}
          >
            {v.name}
          </button>
        ))}
      </div>
      {lockedReason && (
        <p className="mt-2 text-[12.5px] text-ink-600 dark:text-ink-300" role="status">
          {lockedReason}
        </p>
      )}
      <div className="mt-2.5 flex flex-wrap gap-2">
        {!readOnly && (
          <Button
            icon={Plus}
            disabled={variants.length >= MAX_VARIANTS || locked}
            title={variants.length >= MAX_VARIANTS ? t('recipes.tooMany', { max: MAX_VARIANTS }) : undefined}
            onClick={() => ask({ kind: 'new' })}
          >
            {t('recipes.new')}
          </Button>
        )}
        {!readOnly && active && (
          <>
            <Button icon={Pencil} onClick={() => ask({ kind: 'rename', id: active.id })}>
              {t('recipes.rename')}
            </Button>
            <Button icon={Trash2} onClick={() => setConfirmDelete(true)}>
              {t('recipes.delete')}
            </Button>
          </>
        )}
      </div>
      {!readOnly && variants.length === 0 && (
        <p className="mt-2 text-[12.5px] text-ink-500 dark:text-ink-400">{t('recipes.noVariants')}</p>
      )}

      {active && (
        <p
          role="status"
          data-testid="recipe-banner"
          className="mt-3 flex items-start gap-2 rounded-[10px] border border-accent-200 bg-accent-50/70 px-3 py-2 text-[13px] text-ink-800 dark:border-accent-900 dark:bg-accent-950/30 dark:text-ink-100"
        >
          <Copy className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden />
          <span>{t('recipes.banner', { name: active.name })}</span>
        </p>
      )}

      <Dialog
        open={asking !== null}
        onClose={() => setAsking(null)}
        title={asking?.kind === 'rename' ? t('recipes.renameTitle') : t('recipes.newTitle')}
        description={asking?.kind === 'new' ? t('recipes.newBody') : undefined}
        size="sm"
      >
        <form onSubmit={submit} className="space-y-3">
          <HelpLabel help="studio.rcName" label={t('recipes.nameLabel')} className="block text-[13px] font-medium text-ink-800 dark:text-ink-100">
            
            <input
              className="input mt-1 w-full"
              value={name}
              maxLength={64}
              onChange={(e) => setName(e.target.value)}
              aria-invalid={clash || undefined}
              aria-describedby={clash ? 'recipe-name-clash' : undefined}
            />
          </HelpLabel>
          {clash && (
            <p id="recipe-name-clash" role="alert" className="text-[12.5px] text-danger-700 dark:text-danger-400">
              {t('recipes.nameTaken')}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <button type="button" className="btn-secondary" onClick={() => setAsking(null)}>
              {t('recipes.cancel')}
            </button>
            <button type="submit" className="btn-primary" disabled={invalid}>
              {asking?.kind === 'rename' ? t('recipes.save') : t('recipes.create')}
            </button>
          </div>
        </form>
      </Dialog>

      <ConfirmDialog
        open={confirmDelete && !!active}
        title={t('recipes.deleteTitle', { name: active?.name ?? '' })}
        body={
          active && usesOf(active.id) > 0
            ? t('recipes.deleteBodyUsed', { count: usesOf(active.id) })
            : t('recipes.deleteBody')
        }
        confirmLabel={t('recipes.delete')}
        onClose={() => setConfirmDelete(false)}
        onConfirm={() => {
          if (active) onDelete(active.id);
          setConfirmDelete(false);
        }}
      />
    </section>
  );
}
