import type { Api } from './api'

/** What `useData` can load. Pages that name the same data share it. */
export const QUERIES = {
  slots: (api: Api) => api.listSlots(),
  models: (api: Api) => api.getCatalog(),
  connections: (api: Api) => api.listConnections(),
  tokens: (api: Api) => api.listTokens(),
  settings: (api: Api) => api.getSettings(),
  engines: (api: Api) => api.listEngines(),
}
