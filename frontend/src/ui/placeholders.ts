const TYPES = ['text', 'search', 'email', 'url', 'tel', 'password', 'number', 'textarea']
type Field = HTMLInputElement | HTMLTextAreaElement

function fill(field: Field) {
  if (field.hasAttribute('placeholder') || !TYPES.includes(field.type)) return
  const name = field.labels?.[0]?.textContent?.trim() || field.getAttribute('aria-label')
  const text = field.type === 'email' ? 'name@example.com' : name
  if (text) field.placeholder = text
}
const fillAll = (root: ParentNode) => root.querySelectorAll<Field>('input, textarea').forEach(fill)

/** Gives every field without a placeholder its label as one, and mail fields a sample address. Returns the stop function. */
export function trackPlaceholders() {
  fillAll(document)
  const watcher = new MutationObserver((changes) => {
    for (const { addedNodes } of changes) for (const node of addedNodes) if (node instanceof Element && node.parentNode) fillAll(node.parentNode)
  })
  watcher.observe(document.documentElement, { childList: true, subtree: true })
  return () => watcher.disconnect()
}
