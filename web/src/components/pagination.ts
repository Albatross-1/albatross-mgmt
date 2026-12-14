export function paginate<T>(items: readonly T[], requestedPage: number, pageSize: number) {
  const pages = Math.max(1, Math.ceil(items.length / pageSize))
  const page = Math.min(pages - 1, Math.max(0, requestedPage))
  const first = page * pageSize
  return { page, pages, first, items: items.slice(first, first + pageSize) }
}
