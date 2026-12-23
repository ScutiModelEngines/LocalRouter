import type { Backend, Build, Model, Slot, SlotFields } from '../api/api'

/** What the user is choosing for one slot. `remoteName` names the model when no local backend does. */
export interface SlotDraft { model: string; quant: string; engine: string; remoteName: string; backends: Backend[] }

export const hasLocal = ({ backends }: Pick<SlotDraft, 'backends'>) => backends.some(({ kind }) => kind === 'local')
export const localBackend = (): Backend => ({ kind: 'local', connection_id: null, remote_model: '' })

/** An empty slot starts with a local backend when the catalog has a model for it. */
export function draftOf(slot: Slot, models: Model[]): SlotDraft {
  const backends = slot.backends.length || !models.length ? slot.backends.map((backend) => ({ ...backend })) : [localBackend()]
  const draft = { model: slot.model ?? '', quant: slot.quant ?? '', engine: slot.engine ?? '', remoteName: slot.model ?? '', backends }
  return keepUsable(draft, models)
}

const buildsOf = (name: string, models: Model[]) => models.find((model) => model.name === name)?.builds ?? []
const usable = (builds: Build[]) => builds.filter(({ downloaded, activate_ok }) => downloaded && activate_ok)

/** The builds and engines that can run now. */
export function choicesOf({ model, quant }: Pick<SlotDraft, 'model' | 'quant'>, models: Model[]) {
  const builds = usable(buildsOf(model, models))
  return {
    quants: [...new Set(builds.map((build) => build.quant))],
    engines: builds.filter((build) => build.quant === quant).map(({ engine }) => engine),
  }
}

/** Drops a choice that no longer exists, and makes the choice when only one is left. */
export function keepUsable(draft: SlotDraft, models: Model[]): SlotDraft {
  const pick = (value: string, options: string[]) => options.includes(value) ? value : options.length === 1 ? options[0] : ''
  const model = models.some(({ name }) => name === draft.model) ? draft.model : ''
  const quant = pick(draft.quant, choicesOf({ model, quant: '' }, models).quants)
  const engine = pick(draft.engine, choicesOf({ model, quant }, models).engines)
  return { ...draft, model, quant, engine }
}

/** Why a build cannot be chosen, and what to know about the ones that can. */
export function buildNotes(name: string, models: Model[]) {
  return buildsOf(name, models).flatMap((build) => {
    const parts = [
      !build.downloaded && 'Not downloaded',
      !build.downloaded && !build.install_ok && build.install_reason,
      !build.activate_ok && (build.activate_reason || 'This device cannot run it'),
      build.warning,
    ].filter(Boolean)
    return parts.length ? [{ name: `${build.quant} / ${build.engine}`, text: parts.join(' · ') }] : []
  })
}

/** The text of the first problem, or what to send. */
export function slotFields(draft: SlotDraft): SlotFields | string {
  if (!draft.backends.length) return 'Add at least one backend.'
  const local = hasLocal(draft)
  const model = local ? draft.model : draft.remoteName.trim()
  if (!model) return local ? 'Choose a model.' : 'Enter a model name.'
  if (local && !(draft.quant && draft.engine)) return 'Choose a downloaded build and an engine.'
  return {
    model,
    quant: local ? draft.quant : null,
    engine: local ? draft.engine : null,
    backends: draft.backends.map((backend) => ({ ...backend, remote_model: backend.remote_model.trim() })),
  }
}
