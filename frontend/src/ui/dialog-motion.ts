const nativeClose = HTMLDialogElement.prototype.close
const nativeShowModal = HTMLDialogElement.prototype.showModal
const closing = new WeakMap<HTMLDialogElement, () => void>()
const nativeOpen = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, "open")!

Object.defineProperty(HTMLDialogElement.prototype, "open", {
  ...nativeOpen,
  get() { return (nativeOpen.get as () => boolean).call(this) && !closing.has(this) }
})

HTMLDialogElement.prototype.close = function close(value?: string) {
  if (!(nativeOpen.get as () => boolean).call(this) || closing.has(this)) return
  const dialog = this
  this.dataset.closing = ""
  let timer: ReturnType<typeof setTimeout>
  const finish = () => {
    clearTimeout(timer)
    dialog.removeEventListener("animationend", onEnd)
    closing.delete(dialog)
    delete dialog.dataset.closing
    nativeClose.call(dialog, value)
  }
  const onEnd = (event: AnimationEvent) => { if (event.target === dialog && !event.pseudoElement && event.animationName.endsWith("-off")) finish() }
  timer = setTimeout(finish, 450)
  closing.set(this, finish)
  this.addEventListener("animationend", onEnd)
}

HTMLDialogElement.prototype.showModal = function showModal() {
  closing.get(this)?.()
  return nativeShowModal.call(this)
}

document.addEventListener("cancel", (event: Event) => {
  const dialog = event.target
  if (!(dialog instanceof HTMLDialogElement)) return
  dialog.addEventListener("cancel", (later: Event) => {
    if (later.defaultPrevented) return
    later.preventDefault()
    dialog.close()
  }, {once: true})
}, true)

document.addEventListener("submit", (event: Event) => {
  const form = event.target
  if (!(form instanceof HTMLFormElement) || form.method !== "dialog" || event.defaultPrevented) return
  const dialog = form.closest("dialog")
  if (!dialog) return
  event.preventDefault()
  dialog.close((event instanceof SubmitEvent && event.submitter instanceof HTMLButtonElement ? event.submitter.value : undefined) || undefined)
})

export {}
