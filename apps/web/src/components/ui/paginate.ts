export const DEFAULT_PAGE_SIZE = 20;

/** Slice helper shared by paginated lists. */
export function paginate<T>(items: T[], page: number, pageSize = DEFAULT_PAGE_SIZE): T[] {
  return items.slice(page * pageSize, (page + 1) * pageSize);
}

/** Clamp a zero-based page into range when the list has shrunk. */
export function clampPage(page: number, total: number, pageSize = DEFAULT_PAGE_SIZE): number {
  const last = Math.max(0, Math.ceil(total / pageSize) - 1);
  return Math.min(Math.max(0, page), last);
}
