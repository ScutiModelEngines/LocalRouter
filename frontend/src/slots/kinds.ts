import type { Backend, Connection } from '../api/api'

const KINDS: Record<string, { icon: string; note: string }> = {
  chat: { icon: 'chat', note: 'Answers chat messages.' },
  speech: { icon: 'speaker', note: 'Reads text aloud.' },
  transcription: { icon: 'mic', note: 'Writes down speech.' },
  embedding: { icon: 'compass', note: 'Turns text into vectors for search.' },
  rerank: { icon: 'list', note: 'Sorts search results.' },
  image: { icon: 'image', note: 'Makes images from text.' },
  video: { icon: 'video', note: 'Makes videos.' },
  music: { icon: 'music', note: 'Makes music.' },
  decision: { icon: 'sliders', note: 'Picks an action from a JSON object.' },
  ocr: { icon: 'file', note: 'Reads text from images.' },
  cleanup: { icon: 'text', note: 'Tidies dictated text.' },
}
export const kindOf = (slot: string) => KINDS[slot] ?? { icon: 'slots', note: '' }

export const slotTitle = (name: string) => name === 'ocr' ? 'OCR' : name[0].toUpperCase() + name.slice(1)

export const backendName = (backend: Backend, connections?: Connection[]) => backend.kind === 'local' ? 'Local'
  : connections?.find(({ id }) => id === backend.connection_id)?.name ?? `Connection ${backend.connection_id}`
