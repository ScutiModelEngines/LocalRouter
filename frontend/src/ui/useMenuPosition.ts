export interface MenuPositionOptions {
  anchor?: HTMLElement
  point?: {x: number; y: number}
  fit?: boolean
  context?: boolean
}

export function positionMenu(menu: HTMLElement, options: MenuPositionOptions = {}) {
  const {anchor, point, fit = false, context = false} = options
  if (!anchor && !point) return
  const bounds = anchor?.getBoundingClientRect() ?? {left: point!.x, top: point!.y, bottom: point!.y}
  if (fit && anchor) menu.style.width = anchor.offsetWidth + "px"
  const height = window.visualViewport?.height ?? innerHeight
  const above = bounds.top - menu.offsetHeight - 6
  const below = bounds.bottom + 6
  const top = below + menu.offsetHeight <= height - 8 || (above < 8 && height - below > bounds.top) ? below : above
  const left = context || point ? (point?.x ?? bounds.left) : bounds.left
  const y = context || point ? (point?.y ?? bounds.bottom) : top
  menu.style.left = Math.max(8, Math.min(left, innerWidth - menu.offsetWidth - 8)) + "px"
  menu.style.top = Math.max(8, Math.min(y, height - menu.offsetHeight - 8)) + "px"
  const side = context || point || top === below ? "below" : "above"
  const items = [...menu.querySelectorAll("button")]
  const count = Math.min(items.length, 9)
  menu.dataset.side = side
  menu.style.setProperty("--count", String(count))
  items.forEach((item, index) => item.style.setProperty("--rank", String(Math.min(side === "above" ? items.length - 1 - index : index, count - 1))))
  menu.dataset.placed = ""
}
