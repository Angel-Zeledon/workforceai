/** Workspace template of the model documentation: sections on/off, texts and logo. */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { autodocApi, type AutodocSection } from '@/api/automl';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';

const MAX_LOGO_BYTES = 150_000;

function toBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',', 2)[1] ?? '');
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

export function AutodocTemplateCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('automl');
  const qc = useQueryClient();
  const ids = { title: useId(), header: useId(), footer: useId(), logo: useId() };
  const query = useQuery({ queryKey: ['autodoc-template', wsId], queryFn: () => autodocApi.template(wsId) });
  const [title, setTitle] = useState('');
  const [header, setHeader] = useState('');
  const [footer, setFooter] = useState('');
  const [sections, setSections] = useState<AutodocSection[]>([]);
  const [logo, setLogo] = useState<string | undefined>(undefined);
  const [logoError, setLogoError] = useState(false);

  useEffect(() => {
    const d = query.data;
    if (!d) return;
    setTitle(d.title);
    setHeader(d.header_text);
    setFooter(d.footer_text);
    setSections(d.sections);
    setLogo(undefined);
  }, [query.data]);

  const save = useMutation({
    mutationFn: () =>
      autodocApi.saveTemplate(wsId, {
        title,
        header_text: header,
        footer_text: footer,
        sections,
        ...(logo !== undefined ? { logo_png_b64: logo } : {}),
      }),
    onSuccess: (data) => qc.setQueryData(['autodoc-template', wsId], data),
  });

  const all = query.data?.available_sections ?? [];
  const toggle = (s: AutodocSection, on: boolean) =>
    setSections((cur) => (on ? all.filter((x) => x === s || cur.includes(x)) : cur.filter((x) => x !== s)));
  const hasLogo = logo === undefined ? Boolean(query.data?.has_logo) : logo !== '';

  async function pick(file: File | undefined) {
    setLogoError(false);
    if (!file) return;
    if (file.type !== 'image/png' || file.size > MAX_LOGO_BYTES) {
      setLogoError(true);
      return;
    }
    setLogo(await toBase64(file));
  }

  return (
    <section className="card space-y-4" aria-labelledby="autodoc-template-title">
      <h2 id="autodoc-template-title" className="flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t('autodoc.template.title')}
        <HelpTip id={'automl.autodocTemplate' as HelpId} />
      </h2>
      <p className="text-xs text-ink-500 dark:text-ink-400">{t('autodoc.template.description')}</p>
      <fieldset className="space-y-2">
        <legend className="field">{t('autodoc.template.sections')}</legend>
        {all.map((s) => (
          <label key={s} className="flex items-center gap-2 text-sm text-ink-800 dark:text-ink-100">
            <Checkbox
              checked={sections.includes(s)}
              onChange={(on) => toggle(s, on)}
              aria-label={t(`autodoc.section.${s}`)}
            />
            {t(`autodoc.section.${s}`)}
          </label>
        ))}
      </fieldset>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor={ids.title} className="field">
            {t('autodoc.template.docTitle')}
          </label>
            <HelpTip id="automl.autodocTemplate" />
          </div>
          <input id={ids.title} className="input w-full" maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor={ids.header} className="field">
            {t('autodoc.template.header')}
          </label>
            <HelpTip id="automl.adHeader" />
          </div>
          <input id={ids.header} className="input w-full" maxLength={160} value={header} onChange={(e) => setHeader(e.target.value)} />
        </div>
        <div className="sm:col-span-2">
          <div className="flex items-center gap-1">
            <label htmlFor={ids.footer} className="field">
            {t('autodoc.template.footer')}
          </label>
            <HelpTip id="automl.adFooter" />
          </div>
          <input id={ids.footer} className="input w-full" maxLength={240} value={footer} onChange={(e) => setFooter(e.target.value)} />
        </div>
      </div>
      <div>
        <div className="flex items-center gap-1">
          <label htmlFor={ids.logo} className="field">
          {t('autodoc.template.logo')}
        </label>
          <HelpTip id="automl.adLogo" />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input id={ids.logo} type="file" accept="image/png" onChange={(e) => void pick(e.target.files?.[0])} />
          {hasLogo && (
            <Button variant="ghost" onClick={() => setLogo('')}>
              {t('autodoc.template.removeLogo')}
            </Button>
          )}
        </div>
        {logoError && (
          <p role="alert" className="mt-1 text-xs text-red-600 dark:text-red-400">
            {t('autodoc.template.logoError')}
          </p>
        )}
      </div>
      {save.isError && (
        <p role="alert" className="text-xs text-red-600 dark:text-red-400">
          {errorMessage(save.error)}
        </p>
      )}
      {save.isSuccess && <p role="status" className="text-xs text-green-700 dark:text-green-400">{t('autodoc.template.saved')}</p>}
      <Button variant="primary" disabled={save.isPending || sections.length === 0} onClick={() => save.mutate()}>
        {save.isPending ? t('autodoc.template.saving') : t('autodoc.template.save')}
      </Button>
    </section>
  );
}
