export const DEFAULT_PAGE_SIZE = 20;

/** Slice helper shared by paginated lists. */
export function paginate<T>(items: T[], page: number, pageSize = DEFAULT_PAGE_SIZE): T[] {
  return items.slice(page * pageSize, (page + 1) * pageSize);
}
