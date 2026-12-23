import {computed, nextTick, ref, shallowRef} from "vue"
import {APP} from "../app.config"

const KEY = `${APP.key}.sidebar.order`
// Item height plus gap, the same as in styles/shell.css.
const PITCH = 33
const THRESHOLD = 4

/** The user's order of the sidebar pages, changed by dragging or with Alt + Up / Down. */
export function useNavOrder<T extends {to: string}>(pages: readonly T[]) {
  const items = shallowRef<T[]>(saved())
  const drag = ref<{from: number; offset: number} | null>(null)
  const target = computed(() => drag.value ? drag.value.from + Math.round(drag.value.offset / PITCH) : -1)
  let press: {from: number; y: number} | null = null
  let dragged = false

  function saved() {
    const order = (localStorage.getItem(KEY) ?? "").split(",")
    const list = order.flatMap((to) => pages.find((page) => page.to === to) ?? [])
    const known = [...new Set(list)]
    pages.forEach((page, index) => { if (!known.includes(page)) known.splice(index, 0, page) })
    return known
  }

  function move(from: number, to: number) {
    if (from === to || to < 0 || to >= items.value.length) return false
    const next = [...items.value]
    next.splice(to, 0, ...next.splice(from, 1))
    items.value = next
    localStorage.setItem(KEY, next.map((item) => item.to).join(","))
    return true
  }

  /** Where an item is drawn now, in item heights from the top. */
  function place(index: number) {
    if (!drag.value) return index
    const {from, offset} = drag.value
    if (index === from) return from + offset / PITCH
    if (index > from && index <= target.value) return index - 1
    if (index < from && index >= target.value) return index + 1
    return index
  }

  function shift(index: number) {
    return drag.value ? {transform: `translateY(${(place(index) - index) * PITCH}px)`} : undefined
  }

  function down(event: PointerEvent, index: number) {
    if (event.button || !event.isPrimary) return
    press = {from: index, y: event.clientY}
    dragged = false
  }

  function track(event: PointerEvent) {
    if (!press) return
    const offset = event.clientY - press.y
    if (!drag.value) {
      if (Math.abs(offset) < THRESHOLD) return
      ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
      dragged = true
    }
    const last = items.value.length - 1
    drag.value = {from: press.from, offset: Math.min(Math.max(offset, -press.from * PITCH), (last - press.from) * PITCH)}
  }

  async function finish(element: HTMLElement, keep: boolean) {
    press = null
    if (!drag.value) return
    const {from, offset} = drag.value
    const to = keep ? target.value : from
    drag.value = null
    move(from, to)
    await nextTick()
    const rest = offset - (to - from) * PITCH
    element.animate([{transform: `translateY(${rest}px)`}, {transform: "none"}], {duration: 220, easing: "cubic-bezier(.2, .8, .2, 1)"})
  }

  function up(event: PointerEvent) {
    void finish(event.currentTarget as HTMLElement, true)
    // The click that ends a drag comes before this timer.
    setTimeout(() => { dragged = false })
  }

  function cancel(event: Event) { void finish(event.currentTarget as HTMLElement, false) }

  function click(event: MouseEvent) { if (dragged) event.preventDefault() }

  async function key(event: KeyboardEvent, index: number) {
    if (event.key === "Escape") return cancel(event)
    const step = event.key === "ArrowUp" ? -1 : event.key === "ArrowDown" ? 1 : 0
    if (!event.altKey || !step || drag.value) return
    event.preventDefault()
    const element = event.currentTarget as HTMLElement
    if (!move(index, index + step)) return
    await nextTick()
    // Moving the element in the page drops its focus.
    element.focus()
  }

  return {items, drag, place, shift, down, track, up, cancel, click, key}
}
