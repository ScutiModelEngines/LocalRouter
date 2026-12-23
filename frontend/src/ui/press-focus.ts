const field = 'textarea, [contenteditable], input:not([type=checkbox], [type=radio], [type=range], [type=file])'
const moves = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Home', 'End', 'PageUp', 'PageDown']

/** <html data-press> hides focus outlines from a press until the keyboard moves the focus. */
export function trackPressFocus() {
  const root = document.documentElement
  document.addEventListener('pointerdown', () => { root.dataset.press = '' }, true)
  document.addEventListener('keydown', ({ key, target }) => {
    if (key === 'Tab' || (moves.includes(key) && !(target as Element).closest?.(field))) delete root.dataset.press
  }, true)
}
