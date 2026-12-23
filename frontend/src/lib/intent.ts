import type { Router } from 'vue-router'
import type { Api } from '../api/api'
import { prefetch } from './data'

/** Loads the data of a page (`meta.data` in router.ts) as soon as a link to it is hovered, focused or touched. */
export function trackIntent(router: Router, api: Api) {
  const onIntent = ({ target }: Event) => {
    const address = target instanceof Element && target.closest('a[href^="#/"]')?.getAttribute('href')
    if (address) router.resolve(address.slice(1)).meta.data?.forEach((name) => prefetch(api, name))
  }
  for (const type of ['pointerover', 'pointerdown', 'focusin']) document.addEventListener(type, onIntent, { passive: true })
}
