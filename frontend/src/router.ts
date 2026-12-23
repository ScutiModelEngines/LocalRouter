import { shallowRef } from 'vue'
import { createRouter, createWebHashHistory } from 'vue-router'
import type { RouteLocationNormalized, RouteRecordRaw, Router, RouterHistory } from 'vue-router'
import type { Api } from './api/api'
import { APP, HOME } from './app.config'
import { clearData } from './lib/data'
import type { DataName } from './lib/data'
import { errorText } from './lib/format'
import ConnectionsPage from './pages/ConnectionsPage.vue'
import LoginPage from './pages/LoginPage.vue'
import ModelsPage from './pages/ModelsPage.vue'
import NotFoundPage from './pages/NotFoundPage.vue'
import SettingsPage from './pages/SettingsPage.vue'
import SetupPage from './pages/SetupPage.vue'
import SlotsPage from './pages/SlotsPage.vue'
import TokensPage from './pages/TokensPage.vue'

declare module 'vue-router' {
  interface RouteMeta {
    title?: string
    /** Renders outside AppShell. */
    bare?: boolean
    /** Loaded early, when a link to the page is hovered. */
    data?: DataName[]
  }
}

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: HOME },
  { path: '/slots', component: SlotsPage, meta: { title: 'Slots', data: ['slots', 'models', 'connections'] } },
  { path: '/models', component: ModelsPage, meta: { title: 'Models', data: ['models'] } },
  { path: '/connections', component: ConnectionsPage, meta: { title: 'Connections', data: ['connections'] } },
  { path: '/tokens', component: TokensPage, meta: { title: 'Tokens', data: ['tokens'] } },
  { path: '/settings', component: SettingsPage, meta: { title: 'Settings', data: ['settings', 'engines'] } },
  { path: '/login', name: 'login', component: LoginPage, meta: { title: 'Log in', bare: true } },
  { path: '/setup', name: 'setup', component: SetupPage, meta: { title: 'First run', bare: true } },
  { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundPage, meta: { title: 'Page not found' } },
]

/** Where to go after sign-in: `next` only when it is one of the app's own pages. */
export function afterLogin(router: Router, next: unknown): string {
  if (typeof next !== 'string' || !/^\/(?![/\\])/.test(next)) return HOME
  const { name } = router.resolve(next)
  return name === 'login' || name === 'setup' || name === 'not-found' ? HOME : next
}

/** A page that could not open. App.vue shows it with a Retry button. */
export const failed = shallowRef<{ to: string; message: string }>()

/** For `onSessionEnd` of the HttpClient: back to sign-in, then to the page that was open. */
export function sessionEnded(router: Router) {
  const { meta, fullPath } = router.currentRoute.value
  if (!meta.bare) void router.replace({ path: '/login', query: { next: fullPath } })
}

// Hash addresses need no server rules and work below any proxy path.
export function createAppRouter(api: Api, history: RouterHistory = createWebHashHistory()): Router {
  const router = createRouter({ history, routes })
  const login = (to: RouteLocationNormalized) => ({ path: '/login', query: to.path === HOME ? {} : { next: to.fullPath } })
  let known = false

  router.beforeEach(async (to) => {
    const open = to.name === 'login' || to.name === 'setup'
    // A signed-in user never waits for the check. The server guards the data.
    if (known && !open) {
      api.signedIn().then((still) => { if (!still) void router.replace(login(to)) }, () => {})
      return true
    }
    let fresh = false
    try {
      known = await api.signedIn()
      fresh = !known && await api.needsSetup()
    } catch (caught) {
      failed.value = { to: to.fullPath, message: errorText(caught) }
      return false
    }
    if (!known) clearData()
    if (fresh) return to.name === 'setup' || '/setup'
    if (known) return open ? afterLogin(router, to.query.next) : true
    return to.name === 'login' || (open ? '/login' : login(to))
  })
  router.afterEach((to, _from, failure) => {
    document.documentElement.classList.remove('hydrating')
    if (failure) return
    failed.value = undefined
    document.title = `${to.meta.title} · ${APP.name}`
  })
  // Also a page file that did not load, when a page is imported lazily.
  router.onError((_error, to) => {
    document.documentElement.classList.remove('hydrating')
    failed.value = { to: to.fullPath, message: 'This page could not be loaded.' }
  })
  return router
}
