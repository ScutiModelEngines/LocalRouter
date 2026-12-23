export interface TestShape {
  /** Placeholder of the text field. Without it there is none. */
  text?: string
  label?: string
  documents?: boolean
  voice?: boolean
  /** What a chosen file may be. */
  accept?: string
}

const SHAPES: Record<string, TestShape> = {
  chat: { label: 'Message', text: 'Say hello in one sentence.' },
  decision: { label: 'JSON object', text: '{"state": "…", "actions": ["…"]}' },
  cleanup: { label: 'Text', text: 'um so i think we should uh start at nine' },
  embedding: { label: 'Text', text: 'Text to turn into a vector' },
  image: { label: 'Prompt', text: 'A lighthouse at dusk' },
  rerank: { label: 'Query', text: 'What to search for', documents: true },
  speech: { label: 'Text', text: 'Text to read aloud', voice: true },
  transcription: { accept: 'audio/*' },
  ocr: { accept: 'image/*' },
}
export const shapeOf = (slot: string): TestShape => SHAPES[slot] ?? { label: 'Text', text: 'Enter text' }

/** JSON answers get line breaks; everything else stays as it is. */
export function pretty(text: string, mediaType: string) {
  if (mediaType !== 'application/json') return text
  try {
    return JSON.stringify(JSON.parse(text), null, 2)
  } catch {
    return text
  }
}

export function blobOf(base64: string, type: string) {
  return new Blob([Uint8Array.from(atob(base64), (letter) => letter.charCodeAt(0))], { type })
}
