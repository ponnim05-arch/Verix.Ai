export const MAX_BYTES = 15 * 1024 * 1024
const ALLOWED = /\.(pdf|png|jpe?g)$/i

export function checkFile(file: File): string | null {
  if (!ALLOWED.test(file.name)) return 'Unsupported file type. Use PDF, JPG, JPEG or PNG.'
  if (file.size > MAX_BYTES) return 'File is larger than 15 MB. Choose a smaller file or scan at a lower resolution.'
  return null
}

export const fileSize = (bytes: number) => (bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`)
