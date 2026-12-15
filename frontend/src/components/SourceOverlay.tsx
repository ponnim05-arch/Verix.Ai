import { useEffect, useRef, useState } from 'react'

interface Props {
  imageUrl: string
  bbox?: number[] | null
  label?: string
}

export function SourceOverlay({ imageUrl, bbox, label }: Props) {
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
