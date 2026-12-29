import { useEffect, useRef, useState } from 'react'
import type { Mark } from '../lib/authenticity'
import { PlusIcon, MinusIcon } from './Icons'

interface Props {
  imageUrl: string
  marks: Mark[]
  selected: number | null // the number of the chosen finding
  onSelect: (number: number) => void
}

const ZOOMS = [1, 1.5, 2, 3, 4]
const CLOSE_UP = 2

// The page with a numbered frame round every suspicious place. The list of findings is the keyboard route; the frames are
// buttons too, so the page can be explored from either side. Enlarged, the page scrolls inside its frame.
export function RegionViewer({ imageUrl, marks, selected, onSelect }: Props) {
  const [size, setSize] = useState<{ width: number; height: number } | null>(null)
  const [failed, setFailed] = useState(false)
  const [zoom, setZoom] = useState(1)
  const frame = useRef<HTMLDivElement>(null)
  const chosen = marks.find((m) => m.number === selected)
  const pct = (value: number, of: number) => `${(value / of) * 100}%`

  // scroll only inside the viewer, never the whole page
  useEffect(() => {
    const box = frame.current
    if (!box || !size || !chosen) return
    const [x0, y0, x1, y1] = chosen.bbox
    const quiet = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    box.scrollTo?.({
      top: ((y0 + y1) / 2 / size.height) * box.scrollHeight - box.clientHeight / 2,
      left: ((x0 + x1) / 2 / size.width) * box.scrollWidth - box.clientWidth / 2,
      behavior: quiet ? 'auto' : 'smooth',
    })
  }, [chosen, size, zoom])

  if (failed) return <p className="muted-text">The page image could not be loaded.</p>
  const step = (by: number) => setZoom(ZOOMS[Math.min(ZOOMS.length - 1, Math.max(0, ZOOMS.indexOf(zoom) + by))])
  return (
    <div className="viewer">
      <div className="viewer-bar" role="group" aria-label="Page size">
        <button type="button" className="tool-btn" aria-label="Zoom out" disabled={zoom === ZOOMS[0]} onClick={() => step(-1)}><MinusIcon /></button>
        <span className="viewer-zoom" role="status">{Math.round(zoom * 100)}%</span>
        <button type="button" className="tool-btn" aria-label="Zoom in" disabled={zoom === ZOOMS[ZOOMS.length - 1]} onClick={() => step(1)}><PlusIcon /></button>
        {zoom > 1 && <button type="button" className="tool-btn tool-btn-text" onClick={() => setZoom(1)}>Whole page</button>}
        {chosen && zoom === 1 && <button type="button" className="tool-btn tool-btn-text" onClick={() => setZoom(CLOSE_UP)}>Look closer at {chosen.number}</button>}
      </div>
      <div ref={frame} className="region-frame" tabIndex={0} role="group" aria-label={marks.length > 0 ? 'Page with the suspicious places marked' : 'The invoice page'}>
        <div className="page-view" style={{ width: `${zoom * 100}%` }}>
          <img
            src={imageUrl}
            alt="The invoice page"
            onLoad={(e) => setSize({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })}
            onError={() => setFailed(true)}
          />
          {size && marks.map((m) => (
            <button
              key={m.number}
              type="button"
              className={`region region-${m.strength}`}
              aria-pressed={m.number === selected}
              aria-label={`Finding ${m.number}: ${m.title}`}
              onClick={() => onSelect(m.number)}
              style={{
                left: pct(m.bbox[0] - 6, size.width),
                top: pct(m.bbox[1] - 6, size.height),
                width: pct(m.bbox[2] - m.bbox[0] + 12, size.width),
                height: pct(m.bbox[3] - m.bbox[1] + 12, size.height),
              }}
            >
              <span className="region-number" style={{ marginRight: 2 + m.stack * 24 }}>{m.number}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
