import { useEffect, useRef, useState } from 'react'

export interface Region {
  field: string
  label: string
  bbox: number[]
}

interface Props {
  imageUrl: string
  bbox?: number[] | null // the selected field's region; none means nothing is highlighted
  label?: string
  regions?: Region[] // every field's region: click one to select that field
  selected?: string | null
  onSelect?: (field: string) => void
}

const area = (r: Region) => (r.bbox[2] - r.bbox[0]) * (r.bbox[3] - r.bbox[1])

export function SourceOverlay({ imageUrl, bbox, label, regions, selected, onSelect }: Props) {
  const [size, setSize] = useState<{ width: number; height: number } | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const pct = (value: number, of: number) => `${(value / of) * 100}%`
  const key = bbox ? bbox.join(',') : ''

  // bring the selected field's box into view when the page is taller than the screen
  useEffect(() => {
    const quiet = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    box.current?.scrollIntoView?.({ block: 'nearest', behavior: quiet ? 'auto' : 'smooth' })
  }, [key, size])

  return (
    <div className="page-view">
      <img
        src={imageUrl}
        alt="Document page"
        onLoad={(e) => setSize({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })}
      />
      {size && onSelect &&
        // large regions first, so a small one drawn later is on top and stays clickable; a pointer shortcut only,
        // the field list is the keyboard route
        [...(regions ?? [])].sort((a, b) => area(b) - area(a)).filter((r) => r.field !== selected).map((r) => (
          <button
            key={r.field}
            type="button"
            tabIndex={-1}
            className="source-hit"
            aria-label={`Select ${r.label}`}
            title={r.label}
            onClick={() => onSelect(r.field)}
            style={{
              left: pct(r.bbox[0], size.width),
              top: pct(r.bbox[1], size.height),
              width: pct(r.bbox[2] - r.bbox[0], size.width),
              height: pct(r.bbox[3] - r.bbox[1], size.height),
            }}
          />
        ))}
      {bbox && size && (
        <div
          ref={box}
          data-testid="source-box"
          className="source-box"
          role="img"
          aria-label={label ? `Source region of ${label}` : 'Source region of the selected field'}
          style={{
            left: pct(bbox[0], size.width),
            top: pct(bbox[1], size.height),
            width: pct(bbox[2] - bbox[0], size.width),
            height: pct(bbox[3] - bbox[1], size.height),
          }}
        />
      )}
    </div>
  )
}
