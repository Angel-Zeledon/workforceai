/**
 * /a/:token: the hosted chat page of a published agent. No sign-in: the token in the link is the
 * credential. Compact so it works inside an iframe; the conversation is kept per browser with a
 * random session id stored for this token.
 */
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Send } from 'lucide-react';
import { publicAgentApi, type PublicChatAnswer } from '@/api/agentrt';
import { errorMessage } from '@/api/errors';
import { sessionFor, useShipT } from '@/components/agentrt/shipHelpers';

interface ChatLine {
  role: 'user' | 'agent' | 'note';
  text: string;
}

export function PublicAgentChat() {
  const tt = useShipT();
  const { token = '' } = useParams<{ token: string }>();
  const [session] = useState(() => sessionFor(token));
  const [text, setText] = useState('');
  const [lines, setLines] = useState<ChatLine[]>([]);
  const endRef = useRef<HTMLDivElement | null>(null);
  const info = useQuery({ queryKey: ['public-agent', token], queryFn: () => publicAgentApi.info(token), retry: false });
  const send = useMutation({
    mutationFn: (message: string) => publicAgentApi.chat(token, { message, session }),
    onSuccess: (res: PublicChatAnswer) => {
      const line: ChatLine =
        res.status === 'succeeded'
          ? { role: 'agent', text: res.content }
          : res.status === 'waiting_approval'
            ? { role: 'note', text: tt('public.waitingApproval') }
            : res.status === 'queued' || res.status === 'running'
              ? { role: 'note', text: tt('public.stillWorking') }
              : { role: 'note', text: tt('public.couldNotFinish') };
      setLines((cur) => [...cur, line]);
    },
    onError: (e) => setLines((cur) => [...cur, { role: 'note', text: errorMessage(e) }]),
  });
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: 'end' });
  }, [lines.length]);
  const submit = () => {
    const message = text.trim();
    if (!message || send.isPending) return;
    setLines((cur) => [...cur, { role: 'user', text: message }]);
    setText('');
    send.mutate(message);
  };
  if (info.isError) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-white p-4 text-ink-900 dark:bg-ink-950 dark:text-ink-50">
        <p role="alert" className="max-w-sm text-center text-[14px]">
          {tt('public.invalidLink')}
        </p>
      </main>
    );
  }
  return (
    <main className="flex h-screen min-h-[320px] flex-col bg-white text-ink-900 dark:bg-ink-950 dark:text-ink-50">
      <header className="border-b border-ink-200 px-3 py-2 dark:border-ink-800">
        <h1 className="text-[15px] font-semibold">{info.data?.name ?? tt('public.loading')}</h1>
        {info.data?.description ? <p className="text-[12px] text-ink-500 dark:text-ink-400">{info.data.description}</p> : null}
      </header>
      <div className="flex-1 space-y-2 overflow-y-auto px-3 py-3" aria-live="polite">
        {lines.length === 0 ? <p className="text-[13px] text-ink-500 dark:text-ink-400">{tt('public.empty')}</p> : null}
        {lines.map((l, i) => (
          <div
            key={i}
            className={
              l.role === 'user'
                ? 'ml-auto max-w-[85%] whitespace-pre-wrap rounded-lg bg-accent-600 px-3 py-1.5 text-[13px] text-white'
                : l.role === 'agent'
                  ? 'max-w-[85%] whitespace-pre-wrap rounded-lg bg-ink-100 px-3 py-1.5 text-[13px] dark:bg-ink-800'
                  : 'max-w-[85%] text-[12px] italic text-ink-500 dark:text-ink-400'
            }
          >
            {l.text}
          </div>
        ))}
        {send.isPending ? <p className="text-[12px] text-ink-500 dark:text-ink-400">{tt('public.thinking')}</p> : null}
        <div ref={endRef} />
      </div>
      <form
        className="flex items-end gap-2 border-t border-ink-200 p-2 dark:border-ink-800"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <label htmlFor="public-chat-input" className="sr-only">
          {tt('public.message')}
        </label>
        <textarea
          id="public-chat-input"
          rows={2}
          maxLength={4000}
          className="min-h-[2.5rem] flex-1 resize-none rounded-md border border-ink-300 bg-white px-2.5 py-1.5 text-[13px] focus:border-accent-500 focus:outline-none dark:border-ink-600 dark:bg-ink-900"
          placeholder={tt('public.placeholder')}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              submit();
            }
          }}
        />
        <button type="submit" className="btn-primary inline-flex items-center gap-1" disabled={!text.trim() || send.isPending}>
          <Send className="h-4 w-4" aria-hidden />
          {tt('public.send')}
        </button>
      </form>
      <p className="px-3 pb-1.5 text-[10.5px] text-ink-400">{tt('public.footer')}</p>
    </main>
  );
}
