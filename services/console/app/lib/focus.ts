/**
 * Where focus goes after a route change the reader did not start with a link.
 *
 * When a control is removed by the navigation it triggers — a tab whose target is
 * a different route, a row that opens a record — the focused element unmounts and
 * the browser drops focus to `<body>`. The next Tab press then starts at the top
 * of the document, so a keyboard reader loses their place entirely.
 *
 * Moving focus to the page's `h1` is the documented remedy for single-page apps:
 * the heading is a stable, meaningful target, and a screen reader announces the
 * new page. The heading is not in the tab order (`tabindex="-1"`); it is only a
 * programmatic target.
 */
export function focusPageTitle(): void {
  if (typeof document === "undefined") return
  const heading = document.querySelector<HTMLElement>("[data-page-title]")
  if (!heading) return
  heading.focus()
}
