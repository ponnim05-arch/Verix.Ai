export const CROP_PAD = 12

export function cropRect(bbox: number[], width: number, height: number) {
  const x = Math.max(0, Math.floor(bbox[0] - CROP_PAD))
  const y = Math.max(0, Math.floor(bbox[1] - CROP_PAD))
  const right = Math.min(width, Math.ceil(bbox[2] + CROP_PAD))
  const bottom = Math.min(height, Math.ceil(bbox[3] + CROP_PAD))
  return { x, y, w: Math.max(1, right - x), h: Math.max(1, bottom - y) }
}
