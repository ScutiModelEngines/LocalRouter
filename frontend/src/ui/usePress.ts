export const HOLD_MS = 1000
const LOADING_AFTER_MS = 100

let tip: HTMLDivElement | null

export function showTip(button: HTMLElement, text: string) {
  if (!tip) {
    tip = document.createElement("div")
    tip.className = "copy-tip"
    tip.setAttribute("popover", "manual")
    tip.setAttribute("role", "status")
    document.body.append(tip)
  }
  tip.hidePopover?.()
  tip.textContent = text
  delete tip.dataset.placed
  tip.showPopover()
  const anchor = button.getBoundingClientRect(), box = tip.getBoundingClientRect()
  const above = anchor.top - box.height - 6
  tip.style.left = Math.max(4, Math.min(anchor.left + anchor.width / 2 - box.width / 2, innerWidth - box.width - 4)) + "px"
  tip.style.top = (above >= 4 ? above : anchor.bottom + 6) + "px"
  tip.dataset.placed = ""
}

export function hideTip() {
  tip?.hidePopover?.()
}

let live: HTMLElement | undefined
/** Reads the result of a label button aloud. A modal dialog makes everything outside it inert, so the text goes inside. */
function announce(near: HTMLElement, text: string) {
  if (!live) {
    live = document.createElement("div")
    live.className = "sr-only"
    live.style.top = "0"
    live.setAttribute("role", "status")
  }
  const home = near.closest("dialog") ?? document.body
  if (live.parentElement !== home) home.append(live)
  live.textContent = ""
  setTimeout(() => { live!.textContent = text }, 50)
}

/** For a button that disappears with its press. */
export function pressOnly(button: HTMLElement) {
  button.dataset.pressed = ""
  button.addEventListener("animationend", () => delete button.dataset.pressed, {once: true})
}

export interface PressOptions {
  /** Shows loading at once. Without it, loading shows when the work takes longer than a moment. */
  lazy?: boolean
  done?: string | ((value: unknown) => string)
  fail?: string | ((error: unknown) => string)
  loading?: string
  tip?: string | ((value: unknown) => string)
  failTip?: string | ((error: unknown) => string)
  spinner?: string
  label?: HTMLElement
}

export interface PressResult {
  ok: boolean
  value?: unknown
  error?: unknown
}

export async function press(button: HTMLElement, work: () => unknown, options: PressOptions = {}): Promise<PressResult | null> {
  if (button.dataset.pressing !== undefined) return null
  const {lazy = false, done, fail, loading, tip: doneTip, failTip, spinner = "", label} = options
  const isIcon = button.classList.contains("icon-button")
  const box = button.getBoundingClientRect()
  button.dataset.pressing = ""
  button.setAttribute("aria-disabled", "true")
  button.style.width = box.width + "px"
  button.style.height = box.height + "px"
  const use = isIcon ? button.querySelector("use") : null
  const holder = isIcon ? null : label ?? button
  const original = isIcon ? use?.getAttribute("href") : holder?.textContent
  const showLoading = () => {
    if (isIcon) {
      const spin = document.createElement("span")
      spin.className = "spinner press-spinner" + (spinner ? " " + spinner : "")
      button.append(spin)
      button.dataset.loading = ""
    } else if (holder) {
      holder.textContent = loading ?? original ?? ""
      holder.dataset.dots = ""
    }
  }
  const timer = lazy ? showLoading() : setTimeout(showLoading, LOADING_AFTER_MS)
  let ok = true, value: unknown, error: unknown
  try { value = await work(); } catch (caught) { ok = false; error = caught }
  clearTimeout(timer || undefined)
  button.querySelector(".press-spinner")?.remove()
  delete button.dataset.loading
  if (holder) delete holder.dataset.dots
  const state = ok ? "done" : "failed"
  const text = (option: string | ((v: unknown) => string) | undefined, fallback: string): string =>
    typeof option === "function" ? option(ok ? value : error) : option ?? fallback
  let result = ""
  button.dataset[state] = ""
  if (isIcon) {
    use?.setAttribute("href", "#i-" + (ok ? (done ?? "check") : (fail ?? "close")))
    showTip(button, ok ? text(doneTip, "Done") : text(failTip, error instanceof Error ? error.message : "Failed"))
  } else if (holder) {
    result = holder.textContent = ok ? text(done, "Done") : text(fail, "Failed")
    announce(button, result)
  }
  setTimeout(() => {
    delete button.dataset[state]
    delete button.dataset.pressing
    button.removeAttribute("aria-disabled")
    button.style.width = button.style.height = ""
    if (isIcon) { use?.setAttribute("href", original ?? ""); hideTip() }
    else if (holder?.textContent === result) holder.textContent = original ?? ""
  }, HOLD_MS)
  return {ok, value, error}
}

export function setButtonBusy(button: HTMLButtonElement, busy: boolean, disabled = busy) {
  button.disabled = disabled
  button.setAttribute("aria-busy", String(busy))
  const spinner = button.querySelector<HTMLElement>(".spinner")
  if (spinner) spinner.hidden = !busy
}
