import { useEffect, useRef, useState } from 'react'
import { cropRect } from '../lib/crop'

const WIDTH = 360

// One decoded page image per document, shared by every crop that needs it.
const pages = new Map<string, Promise<HTMLImageElement>>()
function loadPage(url: string): Promise<HTMLImageElement> {
  let page = pages.get(url)
  if (!page) {
    page = new Promise((resolve, reject) => {
      const img = new Image()
      img.onload = () => resolve(img)
      img.onerror = () => reject(new Error('The page image could not be loaded.'))
      img.src = url
    })
    page.catch(() => pages.delete(url))
    pages.set(url, page)
  }
  return page
}

// The part of the page a field was read from, scaled up so a person can check it by eye.
export function SourceCrop({ imageUrl, bbox, description }: { imageUrl: string; bbox: number[]; description: string }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [failed, setFailed] = useState(false)
  const [x0, y0, x1, y1] = bbox

  useEffect(() => {
    let live = true
    loadPage(imageUrl)
      .then((img) => {
        const el = canvas.current
        const ctx = el?.getContext?.('2d')
        if (!live || !el || !ctx) return
        const r = cropRect([x0, y0, x1, y1], img.naturalWidth, img.naturalHeight)
        el.width = WIDTH
        el.height = Math.max(24, Math.round((r.h / r.w) * WIDTH))
        ctx.drawImage(img, r.x, r.y, r.w, r.h, 0, 0, el.width, el.height)
      })
      .catch(() => live && setFailed(true))
    return () => {
      live = false
    }
  }, [imageUrl, x0, y0, x1, y1])

  if (failed) return <p className="muted-text">The source region could not be shown.</p>
  return <canvas ref={canvas} className="source-crop" role="img" aria-label={description} width={WIDTH} height={96} />
}
