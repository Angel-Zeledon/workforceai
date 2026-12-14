import { useId, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { FileInspection, FileOptions } from '@/api/connectorsApi';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';

const DELIMS = [
  ['', 'auto'],
  [',', 'comma'],
  [';', 'semicolon'],
  ['\t', 'tab'],
  ['|', 'pipe'],
] as const;
const ENCODINGS = ['', 'utf-8', 'cp1252', 'latin-1', 'utf-16'] as const;
const DECIMALS = [
  ['', 'auto'],
  ['.', 'point'],
  [',', 'comma'],
] as const;

const TEXT_FORMATS = new Set(['csv', 'tsv']);
const SHEET_FORMATS = new Set(['excel', 'ods']);
const PATH_FORMATS = new Set(['json', 'jsonl', 'xml']);

function Labeled({ id, text, help, children }: { id: string; text: string; help: 'delimiter' | 'encoding' | 'decimal' | 'header_row' | 'member' | 'record_path'; children: ReactNode }) {
  return (
    <div>
      <div className="flex items-center gap-1">
        <label className="field" htmlFor={id}>
          {text}
        </label>
        <HelpTip id={`connectors.${help}` as 'connectors.delimiter'} />
      </div>
      {children}
    </div>
  );
}

export interface FileReadingSettingsProps {
  format: string;
  info?: FileInspection;
  options: FileOptions;
  onChange: (options: FileOptions) => void;
}

/** Editable reading settings of a file, pre-filled from what the server detected. */
export function FileReadingSettings({ format, info, options, onChange }: FileReadingSettingsProps) {
  const { t } = useTranslation('connectors');
  const { t: th } = useTranslation('help');
  const title = (k: string) => (th as unknown as (key: string) => string)(`connectors.${k}.title`);
  const base = useId();
  const set = (k: keyof FileOptions) => (v: string) => onChange({ ...options, [k]: v });
  const detected = info?.detected;
  const textual = TEXT_FORMATS.has(format) || format === 'zip' || format === 'gz';
  return (
    <fieldset className="space-y-3 rounded-lg border border-ink-200 p-3 dark:border-ink-700">
      <legend className="px-1 text-xs font-semibold">{t('upload.settings')}</legend>
      {detected && textual && (
        <p className="text-xs text-ink-500">
          {t('upload.detected', {
            delimiter: detected.delimiter === '\t' ? 'tab' : (detected.delimiter ?? '-'),
            encoding: detected.encoding ?? '-',
            decimal: detected.decimal ?? '-',
          })}
        </p>
      )}
      {textual && (
        <>
          <Labeled id={`${base}-d`} text={title('delimiter')} help="delimiter">
            <Select
              id={`${base}-d`}
              value={options.delimiter ?? ''}
              onChange={set('delimiter')}
              options={DELIMS.map(([v, k]) => ({ value: v, label: t(`upload.delimiters.${k}`) }))}
            />
          </Labeled>
          <Labeled id={`${base}-e`} text={title('encoding')} help="encoding">
            <Select
              id={`${base}-e`}
              value={options.encoding ?? ''}
              onChange={set('encoding')}
              options={ENCODINGS.map((v) => ({ value: v, label: t(`upload.encodings.${v || 'auto'}`) }))}
            />
          </Labeled>
          <Labeled id={`${base}-m`} text={title('decimal')} help="decimal">
            <Select
              id={`${base}-m`}
              value={options.decimal ?? ''}
              onChange={set('decimal')}
              options={DECIMALS.map(([v, k]) => ({ value: v, label: t(`upload.decimals.${k}`) }))}
            />
          </Labeled>
        </>
      )}
      {(textual || SHEET_FORMATS.has(format)) && (
        <Labeled id={`${base}-h`} text={title('header_row')} help="header_row">
          <input
            id={`${base}-h`}
            className="input w-full"
            type="number"
            min={1}
            placeholder={t('upload.headerPlaceholder')}
            value={options.header_row ?? ''}
            onChange={(e) => set('header_row')(e.target.value)}
          />
        </Labeled>
      )}
      {(info?.members?.length ?? 0) > 1 && (
        <Labeled id={`${base}-z`} text={title('member')} help="member">
          <Select
            id={`${base}-z`}
            value={options.member ?? info?.members?.[0] ?? ''}
            onChange={set('member')}
            options={(info?.members ?? []).map((m) => ({ value: m, label: m }))}
          />
        </Labeled>
      )}
      {PATH_FORMATS.has(format) && (
        <Labeled id={`${base}-r`} text={title('record_path')} help="record_path">
          <input
            id={`${base}-r`}
            className="input w-full"
            value={options.record_path ?? ''}
            placeholder={t('upload.recordPlaceholder')}
            onChange={(e) => set('record_path')(e.target.value)}
          />
        </Labeled>
      )}
    </fieldset>
  );
}

/** First rows of an inspected file, as they will be read with the current settings. */
export function FilePreview({ info }: { info: FileInspection }) {
  const { t } = useTranslation('connectors');
  const names = info.columns.map((c) => c.name);
  return (
    <div>
      <div className="flex items-center gap-1">
        <span className="field">{t('upload.previewTitle')}</span>
        <HelpTip id="connectors.file_preview" />
        <span className="text-xs text-ink-500">{t('upload.previewColumns', { count: names.length })}</span>
      </div>
      {info.sample_rows.length === 0 ? (
        <p className="text-xs text-ink-500">{t('upload.previewEmpty')}</p>
      ) : (
        <div className="max-h-48 overflow-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr>
                {names.map((n, i) => (
                  <th key={`${n}-${i}`} scope="col" className="whitespace-nowrap py-1 pr-3">
                    {n}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {info.sample_rows.slice(0, 8).map((r, ri) => (
                <tr key={ri} className="border-t border-ink-100 dark:border-ink-800">
                  {names.map((n, i) => (
                    <td key={`${n}-${i}`} className="whitespace-nowrap py-1 pr-3">
                      {String(r[n] ?? '')}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
