import type { Build } from '../api/api'

/** The badge of a build and the text that explains it. */
export function buildState(build: Build) {
  const blocked = !build.downloaded && !build.install_ok
  const text = [
    blocked && (build.install_reason || 'This device cannot hold it'),
    !build.activate_ok && (build.activate_reason || 'This device cannot run it'),
    build.warning,
    build.note,
  ].filter(Boolean)
  return {
    blocked,
    label: build.downloaded ? 'Downloaded' : blocked ? 'Blocked' : 'Not downloaded',
    tone: build.downloaded ? 'positive' : blocked ? 'error' : '',
    // Both checks often give the same reason.
    details: [...new Set(text)].join(' · '),
  }
}
