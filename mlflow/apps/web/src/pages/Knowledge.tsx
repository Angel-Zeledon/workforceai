/**
 * Settings > Knowledge ("Ask your documents"): add PDF / DOCX / TXT / MD files to the
 * workspace, then ask questions answered from them with numbered sources.
 */
import { Fragment, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { BookOpen, FileText, Search, Trash2, Upload } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { knowledgeApi } from '@/api/knowledge';
import type { KnowledgeAnswer, KnowledgeDocument } from '@/api/knowledge';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { formatBytes, formatInteger } from '@/i18n/format';

/** The answer text with its [n] markers as small chips. */
function AnswerText({ text }: { text: string }) {
  const parts = text.split(/(\[\d{1,3}\])/g);
  return (
    <p className="whitespace-pre-wrap text-[14px] leading-relaxed text-ink-800 dark:text-ink-100">
      {parts.map((p, i) =>
        /^\[\d+\]$/.test(p) ? (
          <sup
            key={i}
            className="mx-0.5 rounded bg-accent-100 px-1 py-px text-[11px] font-semibold text-accent-800 dark:bg-accent-900/40 dark:text-accent-200"
          >
            {p.slice(1, -1)}
          </sup>
        ) : (
          <Fragment key={i}>{p}</Fragment>
        ),
      )}
    </p>
  );
}

export function AnswerCard({ result }: { result: KnowledgeAnswer }) {
  const { t } = useTranslation('settings');
  const answered = result.status === 'answered';
  return (
    <Card className="space-y-3 p-4">
      <div className="flex items-center gap-1.5">
        <h3 className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">
          {answered ? t('knowledge.answer') : t('knowledge.dontKnow')}
        </h3>
        <HelpTip id="workspace.ragCitation" />
      </div>
      {answered && result.answer ? (
        <AnswerText text={result.answer} />
      ) : (
        <p className="text-[14px] text-ink-700 dark:text-ink-200">
          {t(`knowledge.reason_${result.reason ?? 'weak_retrieval'}` as 'knowledge.reason_weak_retrieval')}
        </p>
      )}
      {answered ? <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('knowledge.advisory')}</p> : null}
      {result.sources.length > 0 ? (
        <div>
          <h4 className="mb-1.5 text-[12px] font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">
            {answered ? t('knowledge.sources') : t('knowledge.closest')}
          </h4>
          <ol className="space-y-2">
            {result.sources.map((s) => (
              <li
                key={s.n}
                className={`rounded-md border p-2.5 text-[12.5px] ${
                  s.cited
                    ? 'border-accent-300 bg-accent-50/60 dark:border-accent-700 dark:bg-accent-900/20'
                    : 'border-ink-200 dark:border-ink-700'
                }`}
              >
                <div className="mb-1 flex flex-wrap items-center gap-x-2 font-medium text-ink-900 dark:text-ink-50">
                  <span>[{s.n}]</span>
                  <span className="truncate">{s.document}</span>
                  <span className="text-ink-500 dark:text-ink-400">
                    {s.page ? t('knowledge.page', { n: s.page }) : t('knowledge.passage', { n: s.ordinal + 1 })}
                  </span>
                  {s.cited ? (
                    <span className="rounded bg-accent-600 px-1.5 text-[10.5px] font-semibold text-white">
                      {t('knowledge.citedBadge')}
                    </span>
                  ) : null}
                </div>
                <p className="whitespace-pre-wrap text-ink-600 dark:text-ink-300">{s.excerpt}</p>
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </Card>
  );
}

export function Knowledge() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [question, setQuestion] = useState('');
  const [result, setResult] = useState<KnowledgeAnswer | null>(null);
  const [toDelete, setToDelete] = useState<KnowledgeDocument | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const summary = useQuery({ queryKey: ['knowledge', wsId], queryFn: () => knowledgeApi.summary(wsId), enabled: !!wsId });
  const docs = useQuery({
    queryKey: ['knowledge', wsId, 'documents'],
    queryFn: () => knowledgeApi.documents(wsId),
    enabled: !!wsId,
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ['knowledge', wsId] });

  const upload = useMutation({
    mutationFn: (file: File) => knowledgeApi.upload(wsId, file),
    onSuccess: (d) => {
      setNotice(t('knowledge.uploaded', { name: d.name }));
      void refresh();
    },
    onError: () => setNotice(null),
  });
  const remove = useMutation({
    mutationFn: (id: string) => knowledgeApi.remove(wsId, id),
    onSuccess: () => {
      setToDelete(null);
      setResult(null);
      void refresh();
    },
  });
  const ask = useMutation({
    mutationFn: (q: string) => knowledgeApi.ask(wsId, q),
    onSuccess: setResult,
  });

  const s = summary.data;
  const canWrite = s?.can_write === true;
  const list = docs.data ?? [];

  const onAsk = (e: FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (q) ask.mutate(q);
  };

  return (
    <div className="space-y-6">
      <SectionHeader title={t('knowledge.title')} description={t('knowledge.subtitle')} />
      <p className="text-[12.5px] text-ink-600 dark:text-ink-300">
        {t('knowledge.pipelineNote')}{' '}
        <Link className="text-accent-700 underline dark:text-accent-300" to={`/workspaces/${wsId}/rag`}>
          {t('knowledge.pipelineLink')}
        </Link>
      </p>
      <p className="text-[12.5px] text-ink-600 dark:text-ink-300">
        {t('knowledge.pipelineNote')}{' '}
        <Link className="text-accent-700 underline dark:text-accent-300" to={`/workspaces/${wsId}/rag`}>
          {t('knowledge.pipelineLink')}
        </Link>
      </p>

      <Card className="space-y-3 p-4">
        <div className="flex items-center gap-1.5">
          <h3 className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">{t('knowledge.askTitle')}</h3>
          <HelpTip id="workspace.ragChunk" />
        </div>
        {s && !s.llm_available ? (
          <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('knowledge.noModel')}</p>
        ) : (
          <form onSubmit={onAsk} className="flex flex-col gap-2 sm:flex-row">
            <input
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              maxLength={s?.limits.max_question_chars ?? 500}
              placeholder={t('knowledge.askPlaceholder')}
              aria-label={t('knowledge.askTitle')}
              className="min-w-0 flex-1 rounded-md border border-ink-300 bg-white px-3 py-2 text-[14px] dark:border-ink-600 dark:bg-ink-900"
            />
            <Button
              type="submit"
              variant="primary"
              icon={Search}
              disabled={ask.isPending || !question.trim() || (s?.documents ?? 0) === 0}
            >
              {ask.isPending ? t('knowledge.asking') : t('knowledge.ask')}
            </Button>
          </form>
        )}
        {ask.isError ? (
          <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
            {errorMessage(ask.error)}
          </p>
        ) : null}
        {s ? (
          <p className="text-[11.5px] text-ink-500 dark:text-ink-400">
            {s.retrieval === 'hybrid' ? t('knowledge.retrievalHybrid') : t('knowledge.retrievalKeyword')}
          </p>
        ) : null}
      </Card>

      {result ? <AnswerCard result={result} /> : null}

      <section className="space-y-3" aria-label={t('knowledge.docs')}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-[13px] font-semibold text-ink-900 dark:text-ink-50"><WithHelp id="workspace.kbLibrary">{t('knowledge.docs')}</WithHelp></h3>
          {s ? (
            <span className="text-[12px] text-ink-500 dark:text-ink-400">
              {t('knowledge.usage', {
                docs: formatInteger(s.documents),
                maxDocs: formatInteger(s.limits.max_documents),
                chunks: formatInteger(s.chunks),
                maxChunks: formatInteger(s.limits.max_chunks),
              })}
            </span>
          ) : null}
        </div>

        {canWrite && s ? (
          <Card className="space-y-2 p-4">
            <h4 className="text-[13px] font-semibold text-ink-900 dark:text-ink-50"><WithHelp id="workspace.kbUpload">{t('knowledge.uploadTitle')}</WithHelp></h4>
            <p className="text-[12.5px] text-ink-500 dark:text-ink-400">
              {t('knowledge.uploadHint', { mb: s.limits.max_file_mb, pages: s.limits.max_pages })}
            </p>
            <input
              ref={fileRef}
              type="file"
              hidden
              accept=".pdf,.docx,.html,.htm,.txt,.md,.markdown"
              aria-label={t('knowledge.choose')}
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = '';
                if (f) upload.mutate(f);
              }}
            />
            <Button icon={Upload} disabled={upload.isPending} onClick={() => fileRef.current?.click()}>
              {upload.isPending ? t('knowledge.uploading') : t('knowledge.choose')}
            </Button>
            {upload.isError ? (
              <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
                {errorMessage(upload.error)}
              </p>
            ) : null}
            {notice ? <p role="status" className="text-[13px] text-emerald-700 dark:text-emerald-400">{notice}</p> : null}
          </Card>
        ) : s ? (
          <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('knowledge.viewerNote')}</p>
        ) : null}

        {docs.isSuccess && list.length === 0 ? (
          <EmptyState icon={BookOpen} title={t('knowledge.emptyTitle')} description={t('knowledge.emptyBody')} />
        ) : (
          <ul className="divide-y divide-ink-200 rounded-lg border border-ink-200 dark:divide-ink-700 dark:border-ink-700">
            {list.map((d) => (
              <li key={d.id} className="flex items-center gap-3 px-3 py-2.5">
                <FileText className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[13.5px] font-medium text-ink-900 dark:text-ink-50">{d.name}</p>
                  <p className="text-[12px] text-ink-500 dark:text-ink-400">
                    {d.kind.toUpperCase()} · {formatBytes(d.size_bytes)}
                    {d.pages ? ` · ${t('knowledge.colPages')}: ${d.pages}` : ''} · {t('knowledge.colPassages')}:{' '}
                    {formatInteger(d.chunk_count)}
                  </p>
                </div>
                {canWrite ? (
                  <Button variant="ghost" icon={Trash2} onClick={() => setToDelete(d)} aria-label={`${t('knowledge.remove')} ${d.name}`}>
                    <span className="hidden sm:inline">{t('knowledge.remove')}</span>
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>

      <ConfirmDialog
        open={toDelete !== null}
        title={t('knowledge.removeTitle')}
        body={t('knowledge.removeBody', { name: toDelete?.name ?? '' })}
        confirmLabel={t('knowledge.remove')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => toDelete && remove.mutate(toDelete.id)}
        onClose={() => setToDelete(null)}
      />
    </div>
  );
}
