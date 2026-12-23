import { APP } from '../app.config'
import type { Api, Catalog, Connection, Engine, Options, Progress, Settings, Slot, TestResult, Token } from './api'
import { HttpClient, UnauthorizedError } from './http'

// ServiceHub serves several apps from one origin, each below its own path.
const SESSION = `${APP.key}-admin:${location.pathname}`

/** The /admin routes of the router. */
export function adminApi(onSessionEnd?: () => void): Api {
  const drop = () => sessionStorage.removeItem(SESSION)
  const keep = ({ session }: { session: string }) => sessionStorage.setItem(SESSION, session)
  const token = () => sessionStorage.getItem(SESSION)
  const http = new HttpClient({ token, onSessionEnd: () => { drop(); onSessionEnd?.() } })
  const slot = (name: string) => `slots/${encodeURIComponent(name)}`
  const model = (name: string) => `models/${encodeURIComponent(name)}`
  /** Answers false when the session was already over. */
  async function withSession(work: Promise<unknown>) {
    try {
      await work
      return true
    } catch (error) {
      if (!(error instanceof UnauthorizedError)) throw error
      return false
    }
  }

  return {
    async signedIn() {
      const mine = token()
      if (!mine) return false
      const valid = await withSession(http.request('settings', { signIn: true }))
      if (!valid && token() === mine) drop()
      return valid
    },
    needsSetup: async () => (await http.request<{ setup_needed: boolean }>('state')).setup_needed,
    setUp: async (code, password) => keep(await http.request('setup', { method: 'POST', body: { code, password }, signIn: true })),
    signIn: async (password) => keep(await http.request('login', { method: 'POST', body: { password }, signIn: true })),
    async signOut() {
      await withSession(http.request('logout', { method: 'POST', signIn: true }))
      drop()
    },
    listSlots: () => http.request<Slot[]>('slots'),
    saveSlot: (name, body) => http.request(slot(name), { method: 'PUT', body }),
    clearSlot: (name) => http.request(slot(name), { method: 'DELETE' }),
    testSlot: (name, body, signal) => http.request<TestResult>(`${slot(name)}/test`, { method: 'POST', body, signal }),
    getCatalog: () => http.request<Catalog>('models'),
    startDownload: (name, { quant, engine }) => http.request(`${model(name)}/download`, { method: 'POST', body: { quant, engine } }),
    deleteBuild: (name, { quant, engine }) => http.request(`${model(name)}/delete`, { method: 'POST', body: { quant, engine } }),
    getProgress: (signal) => http.request<Progress>('progress', { signal }),
    getOptions: (name, engine, signal) => http.request<Options>(`${model(name)}/options?engine=${encodeURIComponent(engine)}`, { signal }),
    saveOptions: (name, engine, values) => http.request(`${model(name)}/options`, { method: 'PUT', body: { engine, values } }),
    listConnections: () => http.request<Connection[]>('connections'),
    saveConnection: (body, id) => http.request(id === undefined ? 'connections' : `connections/${id}`, { method: id === undefined ? 'POST' : 'PUT', body }),
    removeConnection: (id) => http.request(`connections/${id}`, { method: 'DELETE' }),
    listTokens: () => http.request<Token[]>('tokens'),
    createToken: (name) => http.request('tokens', { method: 'POST', body: { name } }),
    revokeToken: (id) => http.request(`tokens/${id}`, { method: 'DELETE' }),
    getSettings: () => http.request<Settings>('settings'),
    saveSettings: (body) => http.request('settings', { method: 'PUT', body }),
    listEngines: () => http.request<Engine[]>('engines'),
  }
}
