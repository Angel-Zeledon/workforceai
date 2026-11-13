import type { CommentTargetType } from '@/api/types';

/** TanStack Query key of one comment thread. */
export function commentsKey(target: CommentTargetType, targetId: string) {
  return ['comments', target, targetId] as const;
}

/** The `@query` being typed right before the caret, or null. */
export function mentionQuery(text: string, caret: number): string | null {
  const m = /(?:^|[^\w@.])@([\w.+@-]*)$/.exec(text.slice(0, caret));
  return m ? m[1]! : null;
}
