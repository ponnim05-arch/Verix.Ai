import { useState } from 'react'

interface Props {
  imageUrl: string
  bbox?: number[] | null
}

export function SourceOverlay({ imageUrl, bbox }: Props) {
  const [size, setSize] = useState<{ width: number; height: number } | null>(null)
  const pct = (value: number, of: number) => `${(value / of) * 100}%`

  return (
    <div className="page-view">
      <img
        src={imageUrl}
        alt="Document page"
        onLoad={(e) => setSize({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })}
      />
      {bbox && size && (
        <div
          data-testid="source-box"
          className="source-box"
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
