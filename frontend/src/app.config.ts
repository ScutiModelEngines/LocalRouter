/** Everything that names the app. `key` prefixes what it saves in the browser. */
export const APP = { name: 'LocalRouter', key: 'localrouter' }

export const HOME = '/slots'

/** Sidebar on wide screens, bottom bar on phones. Icons are the `i-<name>` symbols in index.html. */
export const NAV = [
  { to: '/slots', label: 'Slots', icon: 'slots' },
  { to: '/models', label: 'Models', icon: 'blocks' },
  { to: '/connections', label: 'Connections', icon: 'plug' },
  { to: '/tokens', label: 'Tokens', icon: 'keys' },
  { to: '/settings', label: 'Settings', icon: 'gear' },
]
