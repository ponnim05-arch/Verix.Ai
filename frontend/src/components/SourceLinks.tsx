import { Link } from './Link'

// Links to the earlier documents a value was filled from. A document that was deleted since still has its id here;
// following the link then says it was not found.
export function SourceLinks({ ids }: { ids: string[] }) {
  return (
    <>
      {ids.map((id, i) => (
        <span key={id}>
          {i > 0 && ', '}
          <Link to={{ name: 'doc', id }} className="text-link" onClick={(e) => e.stopPropagation()}>
            {ids.length === 1 ? 'Source document' : `Source document ${i + 1}`}
          </Link>
        </span>
      ))}
    </>
  )
}
