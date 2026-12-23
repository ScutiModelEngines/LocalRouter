import { beforeEach, expect, test, vi } from 'vitest'
import html from '../index.html?raw'
import { adminApi } from './api/admin'
import type { Build, Model, Slot } from './api/api'
import { APP } from './app.config'
import { draftOf, keepUsable, slotFields } from './slots/draft'

const answer = (status: number, body: unknown) => new Response(JSON.stringify(body), { status })
const server = vi.fn<typeof fetch>()

beforeEach(() => {
  sessionStorage.clear()
  server.mockReset()
  vi.stubGlobal('fetch', server)
  // jsdom does not have it.
  AbortSignal.any ??= ([signal]) => signal
})

test('index.html reads the theme key of the app', () => {
  expect(html).toContain(`'${APP.key}.theme'`)
})

test('the session goes along as a bearer token, and the text of an error reaches the user', async () => {
  const ended = vi.fn()
  const api = adminApi(ended)
  server.mockResolvedValueOnce(answer(401, { detail: 'Wrong password' }))
  await expect(api.signIn('no')).rejects.toThrow('Wrong password')
  expect(ended).not.toHaveBeenCalled()

  server.mockResolvedValueOnce(answer(200, { session: 'abc' }))
  await api.signIn('yes')
  server.mockResolvedValueOnce(answer(200, []))
  await api.listSlots()
  expect(server.mock.lastCall![0]).toBe('admin/slots')
  expect(server.mock.lastCall![1]!.headers).toMatchObject({ Authorization: 'Bearer abc' })
})

test('a form is sent as it is, without a JSON type', async () => {
  server.mockResolvedValueOnce(answer(200, {}))
  const form = new FormData()
  await adminApi().testSlot('chat', form, new AbortController().signal)
  expect(server.mock.lastCall![1]!.body).toBe(form)
  expect(server.mock.lastCall![1]!.headers).not.toHaveProperty('Content-Type')
})

test('a 401 ends the session, but a late answer to an older session does not', async () => {
  const ended = vi.fn()
  const api = adminApi(ended)
  server.mockResolvedValueOnce(answer(200, { session: 'old' }))
  await api.signIn('x')
  let reply!: (response: Response) => void
  server.mockReturnValueOnce(new Promise((done) => { reply = done }))
  const late = api.listSlots()
  server.mockResolvedValueOnce(answer(200, { session: 'new' }))
  await api.signIn('x')
  reply(answer(401, { detail: 'Sign in' }))
  await expect(late).rejects.toThrow('Sign in')
  expect(ended).not.toHaveBeenCalled()

  server.mockResolvedValueOnce(answer(401, { detail: 'Sign in' }))
  await expect(api.listSlots()).rejects.toThrow('Sign in')
  expect(ended).toHaveBeenCalledOnce()
  expect(await api.signedIn()).toBe(false)
})

const build = (quant: string, engine: string, ready = true): Build => ({
  quant, engine, file_mb: 1, note: '', warning: '', install_ok: true, install_reason: '',
  activate_ok: true, activate_reason: '', downloaded: ready, has_options: false,
})
const models: Model[] = [{ name: 'tiny', title: 'Tiny', slot: 'chat', builds: [build('q4', 'ollama'), build('q8', 'ollama', false)] }]
const empty: Slot = { name: 'chat', model: null, quant: null, engine: null, backends: [], active: false }

test('an empty slot starts local, and the only ready build is chosen', () => {
  const draft = draftOf(empty, models)
  expect(draft.backends).toHaveLength(1)
  expect(slotFields(draft)).toBe('Choose a model.')
  expect(slotFields(keepUsable({ ...draft, model: 'tiny' }, models))).toMatchObject({ model: 'tiny', quant: 'q4', engine: 'ollama' })
})

test('a slot with only connections sends its typed name and no build', () => {
  const draft = draftOf({ ...empty, model: 'far', backends: [{ kind: 'connection', connection_id: 2, remote_model: ' big ' }] }, models)
  expect(slotFields(draft)).toEqual({ model: 'far', quant: null, engine: null, backends: [{ kind: 'connection', connection_id: 2, remote_model: 'big' }] })
  expect(slotFields({ ...draft, backends: [] })).toBe('Add at least one backend.')
})
