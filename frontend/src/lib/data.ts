import { shallowRef } from 'vue'
import type { ShallowRef } from 'vue'
import { useApi } from '../api/api'
import type { Api } from '../api/api'
import { QUERIES } from '../api/queries'
import { usePoll } from './usePoll'

export type DataName = keyof typeof QUERIES
type Data<N extends DataName> = Awaited<ReturnType<(typeof QUERIES)[N]>>
interface Entry<T> {
  /** What the server said last. */
  saved?: T
  /** Changes on their way to the server, oldest first. */
  changes: ((data: T) => T)[]
  /** `saved` with those changes: what pages show. */
  view: ShallowRef<T | undefined>
  /** Goes up when an answer already on its way is out of date. */
  version: number
  loading?: Promise<T>
}

let stores = new WeakMap<Api, Map<DataName, Entry<any>>>()

function entryOf<N extends DataName>(api: Api, name: N): Entry<Data<N>> {
  let store = stores.get(api)
  if (!store) stores.set(api, store = new Map())
  let entry = store.get(name)
  if (!entry) store.set(name, entry = { changes: [], view: shallowRef(), version: 0 })
  return entry
}

function show<T>(entry: Entry<T>) {
  if (entry.saved !== undefined) entry.view.value = entry.changes.reduce<T>((data, change) => change(data), entry.saved)
}

/** Everyone who asks while a request runs gets that answer. */
function load<N extends DataName>(api: Api, name: N): Promise<Data<N>> {
  const entry = entryOf(api, name)
  async function run(): Promise<Data<N>> {
    for (;;) {
      const { version } = entry
      const answer = await QUERIES[name](api) as Data<N>
      if (version !== entry.version) continue
      entry.saved = answer
      show(entry)
      return answer
    }
  }
  return entry.loading ??= run().finally(() => { entry.loading = undefined })
}

/** Loads again, also when a request from before a change still runs. */
export function refresh(api: Api, name: DataName) {
  entryOf(api, name).version++
  return load(api, name)
}

/** Data shared by all pages. A page that opens again shows the last data at once and loads the new data behind it. */
export function useData<N extends DataName>(name: N, every = 0) {
  const api = useApi()
  const entry = entryOf(api, name)
  const { error, restart } = usePoll(() => load(api, name), every)
  return { data: entry.view, error, restart: () => { entry.version++; return restart() } }
}

/** The data as it is now, for code outside a page. */
export const dataOf = <N extends DataName>(api: Api, name: N) => entryOf(api, name).view

/** Loads what a page needs before it opens. A failure shows when the page asks for it. */
export function prefetch(api: Api, name: DataName) {
  if (entryOf(api, name).saved === undefined) load(api, name).catch(() => {})
}

/** Shows a change at once and saves it behind. When `save` fails the change goes away and the error is thrown.
 * `update` can run again on newer data, so it sets values and never adds or counts. Without `save` the server already knows. */
export async function change<N extends DataName>(api: Api, name: N, update: (data: Data<N>) => Data<N>, save?: () => Promise<unknown>) {
  const entry = entryOf(api, name)
  entry.changes.push(update)
  show(entry)
  try {
    await save?.()
    if (entry.saved !== undefined) entry.saved = update(entry.saved)
  } finally {
    entry.changes.splice(entry.changes.indexOf(update), 1)
    entry.version++
    show(entry)
  }
}

/** After sign-out, so the next user never sees it. */
export const clearData = () => { stores = new WeakMap() }
