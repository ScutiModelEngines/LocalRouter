/** `near`: the pressed control. A modal dialog makes everything outside it inert, so the helper field goes beside it. */
export async function copyText(text: string, near: HTMLElement): Promise<void> {
  // Plain HTTP on the LAN has no clipboard API, and a frame may not be allowed to use it.
  if (navigator.clipboard && await navigator.clipboard.writeText(text).then(() => true, () => false)) return
  const field = document.createElement('textarea')
  field.value = text
  field.readOnly = true
  field.style.cssText = 'position:fixed;inset:0 auto auto 0;opacity:0'
  near.after(field)
  field.select()
  const copied = document.execCommand('copy')
  field.remove()
  near.focus()
  if (!copied) throw new Error('Copy failed')
}
