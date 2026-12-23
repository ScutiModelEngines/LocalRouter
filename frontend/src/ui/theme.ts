import { computed, ref, watch } from 'vue'
import { APP } from '../app.config'

export type Theme = 'system' | 'light' | 'dark'

/** index.html reads the same key before the first paint. */
export const THEME_KEY = `${APP.key}.theme`
const system = globalThis.matchMedia?.('(prefers-color-scheme: dark)')
const systemDark = ref(!!system?.matches)

function saved(): Theme {
  const value = localStorage.getItem(THEME_KEY)
  return value === 'light' || value === 'dark' ? value : 'system'
}

/** What the user chose. Set it to change the whole app; other tabs follow. */
export const theme = ref<Theme>(saved())
/** What shows now, also when the system decides. */
export const dark = computed(() => theme.value === 'system' ? systemDark.value : theme.value === 'dark')

/** What a button that swaps the two says. */
export const themeLabel = computed(() => dark.value ? 'Use light mode' : 'Use dark mode')
export const swapTheme = () => { theme.value = dark.value ? 'light' : 'dark' }

export function trackTheme() {
  system?.addEventListener('change', ({ matches }) => { systemDark.value = matches })
  addEventListener('storage', ({ key }) => { if (key === THEME_KEY || key === null) theme.value = saved() })
  watch(theme, (value) => {
    if (value === 'system') {
      localStorage.removeItem(THEME_KEY)
      delete document.documentElement.dataset.theme
    } else {
      localStorage.setItem(THEME_KEY, value)
      document.documentElement.dataset.theme = value
    }
  }, { immediate: true, flush: 'sync' })
}
