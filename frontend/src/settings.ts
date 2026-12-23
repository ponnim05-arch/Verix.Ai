// A user's own vision provider and key. Kept in this browser only and sent with each upload;
// the server uses it for that request and never stores it.

export type Provider = 'server' | 'none' | 'openrouter' | 'nvidia'

export interface VisionSettings {
  provider: Provider
  apiKey: string
  model: string
}

export const DEFAULT_SETTINGS: VisionSettings = { provider: 'server', apiKey: '', model: '' }
export const STORAGE_KEY = 'verix.vision'
export const DEFAULT_MODELS = {
  openrouter: 'qwen/qwen4-35b-a3b',
  nvidia: 'nvidia/nemotron-3.5-super-vl-120b-a12b',
} as const
const PROVIDERS: Provider[] = ['server', 'none', 'openrouter', 'nvidia']

export const needsKey = (provider: Provider) => provider === 'openrouter' || provider === 'nvidia'

export function loadSettings(): VisionSettings {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_SETTINGS
    const data = JSON.parse(raw)
    if (
      PROVIDERS.includes(data?.provider) &&
      typeof data.apiKey === 'string' &&
      typeof data.model === 'string'
    ) {
      return { provider: data.provider, apiKey: data.apiKey, model: data.model }
    }
  } catch {
    // unreadable or blocked storage: use the defaults
  }
  return DEFAULT_SETTINGS
}

export function saveSettings(settings: VisionSettings): boolean {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(settings))
    return true
  } catch {
    return false
  }
}

export function clearSettings(): void {
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    // nothing to clear
  }
}

export function visionHeaders(settings: VisionSettings): Record<string, string> {
  if (settings.provider === 'server') return {}
  if (settings.provider === 'none') return { 'X-Vision-Provider': 'none' }
  const headers: Record<string, string> = { 'X-Vision-Provider': settings.provider }
  if (settings.apiKey.trim()) headers['X-Vision-Key'] = settings.apiKey.trim()
  if (settings.model.trim()) headers['X-Vision-Model'] = settings.model.trim()
  return headers
}
