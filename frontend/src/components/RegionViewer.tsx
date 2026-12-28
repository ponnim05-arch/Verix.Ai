import { useEffect, useRef, useState } from 'react'
import type { Mark } from '../lib/authenticity'

interface Props {
  imageUrl: string
  marks: Mark[]
  selected: number | null // the number of the chosen finding
  onSelect: (number: number) => void
}

// The page with a numbered frame round every suspicious place. The list of findings is the keyboard route; the frames are
// buttons too, so the page can be explored from either side.
export function RegionViewer({ imageUrl, marks, selected, onSelect }: Props) {
  const [size, setSize] = useState<{ width: number; height: number } | null>(null)
  const [failed, setFailed] = useState(false)
  const frame = useRef<HTMLDivElement>(null)
  const chosen = marks.find((m) => m.number === selected)
  const pct = (value: number, of: number) => `${(value / of) * 100}%`

  // scroll only inside the viewer, never the whole page
  useEffect(() => {
    const box = frame.current
    if (!box || !size || !chosen) return
    const middle = ((chosen.bbox[1] + chosen.bbox[3]) / 2 / size.height) * box.scrollHeight
    const quiet = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    box.scrollTo?.({ top: middle - box.clientHeight / 2, behavior: quiet ? 'auto' : 'smooth' })
  }, [chosen, size])

  if (failed) return <p className="muted-text">The page image could not be loaded.</p>
  return (
    <div ref={frame} className="region-frame" tabIndex={0} role="group" aria-label="Page with the suspicious places marked">
      <div className="page-view">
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
  )
}
