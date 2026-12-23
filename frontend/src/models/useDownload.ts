import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { useApi } from '../api/api'
import type { BuildChoice, Progress } from '../api/api'
import { errorText } from '../lib/format'

const EVERY_MS = 1000

/** Follows the one download the router can run, also one that started before the page opened. */
export function useDownload(finished: () => void) {
  const api = useApi()
  const progress = shallowRef<Progress>()
  const lost = ref('')
  const starting = ref('')
  const seen = ref(false)
  let controller: AbortController | undefined
  let timer: ReturnType<typeof setTimeout> | undefined
  let gone = false

  /** Until the first answer nobody knows if a download runs. */
  const busy = computed(() => !!starting.value || !progress.value || progress.value.running)

  async function look() {
    if (gone) return
    clearTimeout(timer)
    controller?.abort()
    const { signal } = controller = new AbortController()
    try {
      const now = await api.getProgress(signal)
      if (signal.aborted) return
      const before = progress.value?.running
      progress.value = now
      lost.value = ''
      if (now.running) seen.value = true
      else if (before) finished()
    } catch (caught) {
      if (signal.aborted) return
      lost.value = `${errorText(caught)} Trying again.`
    }
    if (lost.value || progress.value?.running) timer = setTimeout(look, EVERY_MS)
  }

  async function start(model: string, build: BuildChoice, label: string) {
    if (busy.value) return
    starting.value = label
    try {
      await api.startDownload(model, build)
      seen.value = true
      // Counts as running, so the first look sees the end of a very short download.
      progress.value = { active: true, running: true, label, done: 0, total: null, error: '' }
    } finally {
      starting.value = ''
      void look()
    }
  }

  onMounted(look)
  onBeforeUnmount(() => { gone = true; clearTimeout(timer); controller?.abort() })
  return { progress, busy, starting, seen, lost, start }
}
