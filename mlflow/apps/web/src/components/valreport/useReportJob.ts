/**
 * Follows a background report computation: polls `GET /validation-report-jobs/{id}`
 * every second while it is queued or running, and calls `onSettled` once when it
 * ends (succeeded, failed or cancelled) so the caller can reload the report.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { valreportApi } from './valreportApi';
import { jobActive, type ReportJob } from './valreportTypes';

const POLL_MS = 1000;

export function useReportJob(seed: ReportJob | null | undefined, onSettled: (job: ReportJob) => void) {
  const qc = useQueryClient();
  const [started, setStarted] = useState<ReportJob | null>(null);
  // A job started here wins; otherwise the one the server shows (e.g. after a reload).
  const current = started && (jobActive(started) || !jobActive(seed)) ? started : (seed ?? started);
  const id = current?.id ?? null;
  const poll = useQuery({
    queryKey: ['valreport', 'job', id],
    queryFn: () => valreportApi.job(id as string),
    enabled: id !== null && jobActive(current),
    refetchInterval: (query) => (jobActive(query.state.data ?? current) ? POLL_MS : false),
    retry: 2,
  });
  const job = poll.data && poll.data.id === id ? poll.data : current;

  const settledRef = useRef(onSettled);
  settledRef.current = onSettled;
  const notified = useRef<string | null>(null);
  useEffect(() => {
    const d = poll.data;
    if (!d || jobActive(d) || notified.current === d.id) return;
    notified.current = d.id;
    settledRef.current(d);
  }, [poll.data]);

  const cancel = useMutation({
    mutationFn: () => valreportApi.cancelJob(id as string),
    onSuccess: (next) => qc.setQueryData(['valreport', 'job', next.id], next),
  });

  return {
    job,
    active: jobActive(job),
    start: (next: ReportJob) => setStarted(next),
    cancel,
  };
}
