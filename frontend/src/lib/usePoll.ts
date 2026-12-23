import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { errorText } from './format'

/** Loads on mount and, with `every`, again while the tab is visible. One request at a time; a failure keeps the old data. */
export function usePoll<T>(load: (signal: AbortSignal) => Promise<T>, every = 0) {
  const data = shallowRef<T>()
  const error = ref('')
  let controller: AbortController | undefined
  let timer: ReturnType<typeof setTimeout> | undefined

  async function refresh(): Promise<void> {
    if (controller) return
    clearTimeout(timer)
    const mine = controller = new AbortController()
    try {
      const value = await load(mine.signal)
      if (mine.signal.aborted) return
      data.value = value
      error.value = ''
    } catch (caught) {
      if (!mine.signal.aborted) error.value = errorText(caught)
    } finally {
      if (controller === mine) {
        controller = undefined
        if (every && !document.hidden) timer = setTimeout(refresh, every)
      }
    }
  }
  function stop() {
    clearTimeout(timer)
    controller?.abort()
    controller = undefined
  }
  /** Drops a request in flight, whose answer may be from before a change. Answers whether the data arrived. */
  async function restart(): Promise<boolean> {
    stop()
    await refresh()
    return !error.value
  }
  function visibility() {
    if (document.hidden) clearTimeout(timer)
    else void refresh()
  }

  onMounted(() => {
    if (every) document.addEventListener('visibilitychange', visibility)
    void refresh()
  })
  onBeforeUnmount(() => {
    document.removeEventListener('visibilitychange', visibility)
    stop()
  })
  return { data, error, restart }
}
