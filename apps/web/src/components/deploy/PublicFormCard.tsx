/**
 * The deployment's public prediction form: create it, see how many predictions
 * it made, turn it off, replace its link, delete it, and edit what people see
 * (title, description, logo, the questions' names and help, hidden questions with
 * a fixed value, an optional yes/no decision).
 *
 * The link is shown once, right after it is made (create or "New link").
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useId, useRef, useState, type ReactNode } from 'react';
import { ClipboardList, Image as ImageIcon, Loader2, Pencil, RefreshCw, Trash2 } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { publicFormsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type {
  PublicForm,
  PublicFormCreated,
  PublicFormDecision,
  PublicFormField,
} from '@/api/types';
import { CopyField } from '@/components/deploy/CopyField';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Switch } from '@/components/ui/Switch';
import { formatDateTime, formatInteger } from '@/i18n/format';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-900 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const MAX_LOGO_BYTES = 200_000;

type FixedValue = string | number | boolean | null;

interface Draft {
  label: string;
  help: string;
  hidden: boolean;
  fixed: string;
}

function toText(v: FixedValue): string {
  return v === null || v === undefined ? '' : String(v);
}

/** The fixed-value control of a hidden question, typed like the question. */
function FixedInput({
  field,
  value,
  onChange,
  ariaLabel,
}: {
  field: PublicFormField;
  value: string;
  onChange: (v: string) => void;
  ariaLabel: string;
}) {
  const { t } = useTranslation('deploy');
  if (field.kind === 'choice' || field.kind === 'yesno') {
    const options =
      field.kind === 'yesno'
        ? [
            { v: 'true', l: t('publicForm.yes') },
            { v: 'false', l: t('publicForm.no') },
          ]
        : (field.options ?? []).map((o) => ({ v: String(o), l: String(o) }));
    return (
      <select aria-label={ariaLabel} className={INPUT} value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map((o) => (
          <option key={o.v} value={o.v}>
            {o.l}
          </option>
        ))}
      </select>
    );
  }
  return (
    <input
      aria-label={ariaLabel}
      className={INPUT}
      type={field.kind === 'date' ? 'date' : field.kind === 'number' ? 'number' : 'text'}
      step={field.kind === 'number' ? (field.integer ? 1 : 'any') : undefined}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

function FormEditor({
  deploymentId,
  form,
  onClose,
}: {
  deploymentId: string;
  form: PublicForm;
  onClose: () => void;
}) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [title, setTitle] = useState(form.title);
  const [description, setDescription] = useState(form.description);
  const [drafts, setDrafts] = useState<Record<string, Draft>>(() =>
    Object.fromEntries(
      form.fields.map((f) => [f.key, { label: f.label, help: f.help, hidden: f.hidden, fixed: toText(f.default) }]),
    ),
  );
  const binary = form.task === 'classification' && form.classes.length === 2;
  const [decisionOn, setDecisionOn] = useState(form.decision !== null);
  const [decision, setDecision] = useState<PublicFormDecision>(
    form.decision ?? {
      positive_class: form.classes[0] ?? '',
      threshold: 0.5,
      yes_text: t('publicForm.yes'),
      no_text: t('publicForm.no'),
    },
  );
  const [saved, setSaved] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const [logoError, setLogoError] = useState<string | null>(null);
  const logoId = useId();

  const visible = Object.values(drafts).filter((d) => !d.hidden).length;
  const refresh = () => qc.invalidateQueries({ queryKey: ['deployment-form', deploymentId] });

  const save = useMutation({
    mutationFn: () =>
      publicFormsApi.patch(deploymentId, {
        title,
        description,
        fields: form.fields.map((f) => {
          const d = drafts[f.key]!;
          const base = { key: f.key, label: d.label, help: d.help, hidden: d.hidden };
          if (!d.hidden) return base;
          return { ...base, default: d.fixed === '' ? null : d.fixed };
        }),
        ...(binary ? { decision: decisionOn ? decision : null } : {}),
      }),
    onSuccess: () => {
      setSaved(true);
      void refresh();
    },
  });
  const upload = useMutation({
    mutationFn: (file: File) => publicFormsApi.setLogo(deploymentId, file),
    onSuccess: refresh,
  });
  const removeLogo = useMutation({
    mutationFn: () => publicFormsApi.removeLogo(deploymentId),
    onSuccess: refresh,
  });
  const set = (key: string, patch: Partial<Draft>) => {
    setSaved(false);
    setDrafts((d) => ({ ...d, [key]: { ...d[key]!, ...patch } }));
  };

  return (
    <Dialog
      open
      onClose={onClose}
      size="lg"
      title={t('publicForm.editTitle')}
      description={t('publicForm.editIntro')}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t('publicForm.close')}
          </Button>
          <Button
            variant="primary"
            icon={save.isPending ? Loader2 : undefined}
            disabled={save.isPending || visible === 0}
            onClick={() => save.mutate()}
          >
            {save.isPending ? t('publicForm.saving') : t('publicForm.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <HelpLabel help="deploy.pubFormTitle" label={t('publicForm.formTitle')} className="mb-1 block text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
              <input
                className={`${INPUT} mt-1 font-normal`}
                maxLength={120}
                value={title}
                onChange={(e) => {
                  setSaved(false);
                  setTitle(e.target.value);
                }}
              />
            </HelpLabel>
          </div>
          <div>
            <HelpLabel help="deploy.pubFormDescription" label={t('publicForm.formDescription')} className="mb-1 block text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
              <input
                className={`${INPUT} mt-1 font-normal`}
                maxLength={500}
                value={description}
                onChange={(e) => {
                  setSaved(false);
                  setDescription(e.target.value);
                }}
              />
            </HelpLabel>
          </div>
        </div>

        <div>
          <p className="text-[12.5px] font-medium text-ink-700 dark:text-ink-200">{t('publicForm.logo')}</p>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <input
              ref={fileRef}
              id={logoId}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              className="sr-only"
              aria-label={t('publicForm.logoUpload')}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = '';
                if (!file) return;
                if (file.size > MAX_LOGO_BYTES) {
                  setLogoError(t('publicForm.logoNote'));
                  return;
                }
                setLogoError(null);
                upload.mutate(file);
              }}
            />
            <Button
              variant="secondary"
              icon={upload.isPending ? Loader2 : ImageIcon}
              disabled={upload.isPending}
              onClick={() => fileRef.current?.click()}
            >
              {form.has_logo ? t('publicForm.logoReplace') : t('publicForm.logoUpload')}
            </Button>
            {form.has_logo && (
              <Button variant="secondary" icon={Trash2} disabled={removeLogo.isPending} onClick={() => removeLogo.mutate()}>
                {t('publicForm.logoRemove')}
              </Button>
            )}
            <span className="text-[12px] text-ink-500 dark:text-ink-400">
              {form.has_logo ? t('publicForm.logoSet') : t('publicForm.logoNote')}
            </span>
          </div>
          {(logoError || upload.error || removeLogo.error) && (
            <p role="alert" className="mt-1 text-[12.5px] text-red-600 dark:text-red-400">
              {logoError ?? errorMessage(upload.error ?? removeLogo.error)}
            </p>
          )}
        </div>

        <div>
          <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{t('publicForm.questions')}</h3>
          <p className="mb-2 text-[12.5px] text-ink-500 dark:text-ink-400">
            {t('publicForm.questionsNote')} {t('publicForm.defaultNamesNote')}
          </p>
          <ul className="space-y-2">
            {form.fields.map((f) => {
              const d = drafts[f.key]!;
              return (
                <li
                  key={f.key}
                  className="rounded-lg border border-[#ececef] p-2.5 dark:border-ink-800"
                  data-testid={`q-${f.key}`}
                >
                  <div className="mb-1.5 flex items-center justify-between gap-2">
                    <span className="font-mono text-[11.5px] text-ink-500 dark:text-ink-400">
                      {f.column} · {t(`publicForm.kind.${f.kind}`)}
                    </span>
                    <span className="inline-flex items-center gap-1.5 text-[12.5px] text-ink-700 dark:text-ink-200">
                      {t('publicForm.qHide')}
                      <Switch
                        checked={d.hidden}
                        aria-label={t('publicForm.qHideAria', { label: d.label })}
                        onChange={(v) => set(f.key, { hidden: v })}
                      />
                    </span>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    <input
                      aria-label={`${t('publicForm.qLabel')} ${f.column}`}
                      className={INPUT}
                      maxLength={80}
                      value={d.label}
                      onChange={(e) => set(f.key, { label: e.target.value })}
                    />
                    <input
                      aria-label={`${t('publicForm.qHelp')} ${f.column}`}
                      placeholder={t('publicForm.qHelp')}
                      className={INPUT}
                      maxLength={200}
                      value={d.help}
                      onChange={(e) => set(f.key, { help: e.target.value })}
                    />
                  </div>
                  {f.kind === 'choice' && (
                    <p className="mt-1.5 text-[12px] text-ink-500 dark:text-ink-400">
                      {t('publicForm.choicesShown', { list: (f.options ?? []).slice(0, 12).join(', ') })}
                    </p>
                  )}
                  {d.hidden && (
                    <div className="mt-2">
                      <p className="mb-1 text-[12px] text-ink-500 dark:text-ink-400">
                        {t('publicForm.qFixed')}: {t('publicForm.qFixedNote')}
                      </p>
                      <FixedInput
                        field={f}
                        value={d.fixed}
                        ariaLabel={`${t('publicForm.qFixed')} ${f.column}`}
                        onChange={(v) => set(f.key, { fixed: v })}
                      />
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          {visible === 0 && (
            <p role="alert" className="mt-1 text-[12.5px] text-red-600 dark:text-red-400">
              {t('publicForm.needOneVisible')}
            </p>
          )}
        </div>

        {binary && (
          <div>
            <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">
              {t('publicForm.decisionTitle')}
            </h3>
            <p className="mb-2 text-[12.5px] text-ink-500 dark:text-ink-400">{t('publicForm.decisionNote')}</p>
            <div className="mb-2 flex items-center gap-2 text-[13px]">
              <Switch
                checked={decisionOn}
                aria-label={t('publicForm.decisionOn')}
                onChange={(v) => {
                  setSaved(false);
                  setDecisionOn(v);
                }}
              />
              {t('publicForm.decisionOn')}
            </div>
            {decisionOn && (
              <div className="grid gap-2 sm:grid-cols-2">
                <div className="flex items-center gap-1">
                  <label className="text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
                  {t('publicForm.decisionClass')}
                  <select
                    className={`${INPUT} mt-1 font-normal`}
                    value={decision.positive_class}
                    onChange={(e) => setDecision({ ...decision, positive_class: e.target.value })}
                  >
                    {form.classes.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
                  <HelpTip id="deploy.decisionRule" />
                </div>
                <div className="flex items-center gap-1">
                  <label className="text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
                  {t('publicForm.decisionLimit')}
                  <input
                    className={`${INPUT} mt-1 font-normal`}
                    type="number"
                    min={1}
                    max={99}
                    value={Math.round(decision.threshold * 100)}
                    onChange={(e) =>
                      setDecision({
                        ...decision,
                        threshold: Math.min(99, Math.max(1, Number(e.target.value) || 50)) / 100,
                      })
                    }
                  />
                </label>
                  <HelpTip id="deploy.pubDecisionLimit" />
                </div>
                <div className="flex items-center gap-1">
                  <label className="text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
                  {t('publicForm.decisionYes')}
                  <input
                    className={`${INPUT} mt-1 font-normal`}
                    maxLength={40}
                    value={decision.yes_text}
                    onChange={(e) => setDecision({ ...decision, yes_text: e.target.value })}
                  />
                </label>
                  <HelpTip id="deploy.pubDecisionText" />
                </div>
                <label className="text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
                  {t('publicForm.decisionNo')}
                  <input
                    className={`${INPUT} mt-1 font-normal`}
                    maxLength={40}
                    value={decision.no_text}
                    onChange={(e) => setDecision({ ...decision, no_text: e.target.value })}
                  />
                </label>
              </div>
            )}
          </div>
        )}

        {saved && (
          <p role="status" className="text-[12.5px] text-emerald-700 dark:text-emerald-400">
            {t('publicForm.saved')}
          </p>
        )}
        {save.error && (
          <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
            {errorMessage(save.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}

/** A two-step button: the first click asks, the second does it. */
function ConfirmButton({
  label,
  title,
  body,
  confirmLabel,
  icon,
  onConfirm,
  busy,
}: {
  label: string;
  title: string;
  body: string;
  confirmLabel: string;
  icon: typeof Trash2;
  onConfirm: () => void;
  busy: boolean;
}) {
  const { t } = useTranslation('deploy');
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="secondary" icon={icon} disabled={busy} onClick={() => setOpen(true)}>
        {label}
      </Button>
      {open && (
        <Dialog
          open
          onClose={() => setOpen(false)}
          size="sm"
          title={title}
          footer={
            <>
              <Button variant="secondary" onClick={() => setOpen(false)}>
                {t('publicForm.cancel')}
              </Button>
              <Button
                variant="primary"
                onClick={() => {
                  setOpen(false);
                  onConfirm();
                }}
              >
                {confirmLabel}
              </Button>
            </>
          }
        >
          <p className="text-[13.5px] text-ink-700 dark:text-ink-200">{body}</p>
        </Dialog>
      )}
    </>
  );
}

export function PublicFormCard({
  deploymentId,
  active,
  canWrite,
}: {
  deploymentId: string;
  active: boolean;
  canWrite: boolean;
}) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const key = ['deployment-form', deploymentId];
  const state = useQuery({ queryKey: key, queryFn: () => publicFormsApi.get(deploymentId), retry: false });
  const [fresh, setFresh] = useState<PublicFormCreated | null>(null);
  const [editing, setEditing] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: key });

  const create = useMutation({
    mutationFn: () => publicFormsApi.create(deploymentId),
    onSuccess: (made) => {
      setFresh(made);
      void refresh();
    },
  });
  const rotate = useMutation({
    mutationFn: () => publicFormsApi.rotate(deploymentId),
    onSuccess: (made) => {
      setFresh(made);
      void refresh();
    },
  });
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => publicFormsApi.patch(deploymentId, { enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => publicFormsApi.remove(deploymentId),
    onSuccess: () => {
      setFresh(null);
      void refresh();
    },
  });

  const data = state.data;
  const form = data?.form ?? null;
  const error = create.error ?? rotate.error ?? toggle.error ?? remove.error;

  let body: ReactNode;
  if (state.isLoading) {
    body = <p className="text-[13px] text-ink-500">{t('states.loading', { ns: 'common' })}</p>;
  } else if (state.isError || !data) {
    body = (
      <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
        {t('publicForm.loadFailed')}
      </p>
    );
  } else if (!form) {
    body = (
      <div className="space-y-2">
        <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('publicForm.none')}</p>
        {!data.sharing_enabled ? (
          <p className="text-[12.5px] text-amber-700 dark:text-amber-300">{t('publicForm.sharingOff')}</p>
        ) : !data.available ? (
          <p className="text-[12.5px] text-amber-700 dark:text-amber-300">{t('publicForm.unavailable')}</p>
        ) : !canWrite ? (
          <p className="text-[12.5px] text-ink-500">{t('publicForm.readOnly')}</p>
        ) : !active ? (
          <p className="text-[12.5px] text-ink-500">{t('publicForm.notActive')}</p>
        ) : (
          <Button
            variant="primary"
            icon={create.isPending ? Loader2 : ClipboardList}
            disabled={create.isPending}
            onClick={() => create.mutate()}
          >
            {create.isPending ? t('publicForm.creating') : t('publicForm.create')}
          </Button>
        )}
      </div>
    );
  } else {
    const month = form.month_cap === null
      ? t('publicForm.monthUnlimited', { used: formatInteger(form.predictions_month) })
      : t('publicForm.monthOf', {
          used: formatInteger(form.predictions_month),
          cap: formatInteger(form.month_cap),
        });
    body = (
      <div className="space-y-3">
        {fresh && (
          <div className="space-y-1.5 rounded-lg bg-accent-50 p-2.5 dark:bg-ink-800">
            <p className="text-[13px] font-medium text-ink-900 dark:text-ink-50">{t('publicForm.createdTitle')}</p>
            <CopyField label={t('publicForm.linkLabel')} value={fresh.url} />
            <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{t('publicForm.createdNote')}</p>
          </div>
        )}
        <dl className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
          <div>
            <dt className="text-[11.5px] text-ink-500">{t('publicForm.predictions')}</dt>
            <dd className="font-mono text-lg tabular-nums">{formatInteger(form.predictions_total)}</dd>
          </div>
          <div>
            <dt className="text-[11.5px] text-ink-500">{t('publicForm.thisMonth')}</dt>
            <dd className="font-mono text-[14px] tabular-nums">{month}</dd>
          </div>
          <div className="col-span-2 sm:col-span-1">
            <dt className="text-[11.5px] text-ink-500">{t('publicForm.title')}</dt>
            <dd className="break-words text-[13px]">{form.title}</dd>
          </div>
        </dl>
        {!form.enabled && (
          <p role="status" className="text-[12.5px] text-amber-700 dark:text-amber-300">
            {t('publicForm.unpublished')}
          </p>
        )}
        <p className="text-[12px] text-ink-500">
          {form.last_used_at
            ? t('publicForm.lastUsed', { date: formatDateTime(form.last_used_at) })
            : t('publicForm.neverUsed')}
        </p>
        {!data.sharing_enabled && (
          <p className="text-[12.5px] text-amber-700 dark:text-amber-300">{t('publicForm.sharingOff')}</p>
        )}
        {canWrite ? (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" icon={Pencil} onClick={() => setEditing(true)}>
              {t('publicForm.edit')}
            </Button>
            <Button
              variant={form.enabled ? 'secondary' : 'primary'}
              disabled={toggle.isPending}
              onClick={() => toggle.mutate(!form.enabled)}
            >
              {form.enabled ? t('publicForm.turnOff') : t('publicForm.publish')}
            </Button>
            <ConfirmButton
              label={t('publicForm.newLink')}
              title={t('publicForm.newLinkTitle')}
              body={t('publicForm.newLinkBody')}
              confirmLabel={t('publicForm.newLinkConfirm')}
              icon={RefreshCw}
              busy={rotate.isPending}
              onConfirm={() => rotate.mutate()}
            />
            <ConfirmButton
              label={t('publicForm.remove')}
              title={t('publicForm.removeTitle')}
              body={t('publicForm.removeBody')}
              confirmLabel={t('publicForm.removeConfirm')}
              icon={Trash2}
              busy={remove.isPending}
              onConfirm={() => remove.mutate()}
            />
          </div>
        ) : (
          <p className="text-[12.5px] text-ink-500">{t('publicForm.readOnly')}</p>
        )}
        {editing && <FormEditor deploymentId={deploymentId} form={form} onClose={() => setEditing(false)} />}
      </div>
    );
  }

  return (
    <Card
      header={
        <>
          <ClipboardList className="h-4 w-4 text-ink-500" aria-hidden />
          <span className="inline-flex items-center gap-1">
            {t('publicForm.title')}
            <HelpTip id="deploy.publicForm" />
          </span>
          {form && (
            <StatusChip tone={form.enabled ? 'success' : 'neutral'}>
              {form.enabled ? t('publicForm.stateOn') : t('publicForm.stateOff')}
            </StatusChip>
          )}
        </>
      }
    >
      <p className="mb-2 text-[12.5px] text-ink-500 dark:text-ink-400">{t('publicForm.subtitle')}</p>
      {body}
      {error && (
        <p role="alert" className="mt-2 text-[12.5px] text-red-600 dark:text-red-400">
          {errorMessage(error)}
        </p>
      )}
    </Card>
  );
}
