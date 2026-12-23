import { inject } from 'vue'
import type { InjectionKey } from 'vue'

export interface Backend { kind: 'local' | 'connection'; connection_id: number | null; remote_model: string }
export interface Slot {
  name: string
  model: string | null
  quant: string | null
  engine: string | null
  backends: Backend[]
  active: boolean
}
export interface SlotFields { model: string; quant: string | null; engine: string | null; backends: Backend[] }

export interface Build {
  quant: string
  engine: string
  file_mb: number | null
  note: string
  warning: string
  install_ok: boolean
  install_reason: string
  activate_ok: boolean
  activate_reason: string
  downloaded: boolean
  has_options: boolean
}
export interface Model { name: string; title: string; slot: string; builds: Build[] }
export interface Hardware {
  cpu_cores?: number | null
  arch?: string | null
  ram_total_mb?: number | null
  disk_free_mb?: number | null
  gpu?: { name: string; vram_total_mb: number } | null
}
export interface Catalog { models: Model[]; hardware: Hardware | null }
export type BuildChoice = Pick<Build, 'quant' | 'engine'>

/** The one download that can run. `total` is null while its size is unknown. */
export interface Progress { active: boolean; running: boolean; label: string | null; done: number; total: number | null; error: string }

export interface OptionField { key: string; label: string; min: number; max: number; help?: string }
export interface Options { fields: OptionField[]; values: Record<string, number> }

export interface Connection { id: number; name: string; url: string; has_token: boolean }
/** Without `token` the saved one stays. */
export interface ConnectionFields { name: string; url: string; token?: string }

/** Times are Unix seconds. */
export interface Token { id: number; name: string; created_at: number; last_used_at: number | null }

/** `ollama_url`, and `worker_url_<name>` for each worker with its own address. */
export type Settings = Record<string, string>
export interface Engine { name: string; healthy: boolean; workers?: { name: string; healthy: boolean }[] }

export interface TestResult {
  backend: string
  ms: number
  media_type: string
  text: string | null
  audio_base64: string | null
  image_base64: string | null
}

export interface Api {
  signedIn(): Promise<boolean>
  /** No password is set yet: the app opens its first-run page. */
  needsSetup(): Promise<boolean>
  setUp(code: string, password: string): Promise<void>
  signIn(password: string): Promise<void>
  signOut(): Promise<void>
  listSlots(): Promise<Slot[]>
  saveSlot(name: string, fields: SlotFields): Promise<void>
  clearSlot(name: string): Promise<void>
  testSlot(name: string, form: FormData, signal: AbortSignal): Promise<TestResult>
  getCatalog(): Promise<Catalog>
  startDownload(model: string, build: BuildChoice): Promise<void>
  deleteBuild(model: string, build: BuildChoice): Promise<void>
  getProgress(signal: AbortSignal): Promise<Progress>
  getOptions(model: string, engine: string, signal: AbortSignal): Promise<Options>
  saveOptions(model: string, engine: string, values: Record<string, number>): Promise<void>
  listConnections(): Promise<Connection[]>
  /** Without `id` it adds a connection. */
  saveConnection(fields: ConnectionFields, id?: number): Promise<void>
  removeConnection(id: number): Promise<void>
  listTokens(): Promise<Token[]>
  /** `token` comes only now; the server keeps no readable copy. */
  createToken(name: string): Promise<Token & { token: string }>
  revokeToken(id: number): Promise<void>
  getSettings(): Promise<Settings>
  saveSettings(settings: Settings): Promise<void>
  listEngines(): Promise<Engine[]>
}

export const apiKey: InjectionKey<Api> = Symbol('api')
export const useApi = () => inject(apiKey)!
