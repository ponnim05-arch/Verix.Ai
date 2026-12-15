import { useEffect, useRef, useState } from 'react'
import { imageUrl, removeReview, reviewField } from '../api'
import type { ReviewInput } from '../apitypes'
import { ConfidenceChip } from '../components/ConfidenceChip'
import { Link } from '../components/Link'
import { ReviewedNote, ReviewForm } from '../components/ReviewForm'
import { SourceCrop } from '../components/SourceCrop'
import { StatusChip } from '../components/StatusChip'
import { fieldLabel, isReviewed, plural } from '../lib/fields'
import { queueItems } from '../lib/queue'
import type { QueueItem } from '../lib/queue'
import { useToast } from '../toast-context'
import { MAX_REVIEW_DOCS, useWorkspace } from '../workspace-context'

type Tab = 'pending' | 'reviewed'

function Item({ item, onReview, onRemove }: { item: QueueItem; onReview: (i: QueueItem, input: ReviewInput) => Promise<void>; onRemove: (i: QueueItem) => Promise<void> }) {
  const { doc, field } = item
  const label = fieldLabel(field.field)
  const bbox = field.source?.bbox
  return (
    <li className="queue-item" data-queue-item tabIndex={-1} aria-label={`${label} in ${doc.filename}`}>
      <div className="queue-source">
        {bbox ? (
          <SourceCrop imageUrl={imageUrl(doc.id)} bbox={bbox} description={`Source region for ${label} in ${doc.filename}`} />
        ) : (
          <p className="muted-text">No source region was recorded for this field.</p>
        )}
      </div>
      <div className="queue-body">
        <div className="queue-title">
          <h3>{label}</h3>
          <StatusChip field={field} />
          <Link to={{ name: 'doc', id: doc.id }} className="text-link">{doc.filename}</Link>
        </div>
        <p className="queue-reading">
          {field.original_value !== null ? <>Read as: <code className="mono">{field.original_value}</code></> : <span className="value-missing">Could not read</span>}
        </p>
        {field.suggestion && (
          <p className="queue-reading">
            Machine suggestion (not verified): <code className="mono">{field.suggestion.value}</code>
          </p>
        )}
        <div className="queue-conf"><ConfidenceChip field={field} /></div>
        {isReviewed(field) ? (
          <ReviewedNote field={field} onRemove={() => onRemove(item)} />
        ) : (
          <ReviewForm field={field} onSave={(input) => onReview(item, input)} />
        )}
      </div>
    </li>
  )
}

export function ReviewQueuePage() {
  const { loaded, error, reviewDocs, capped, applyDocument } = useWorkspace()
  const toast = useToast()
  const [tab, setTab] = useState<Tab>('pending')
  const focusAt = useRef<number | null>(null)
  const list = useRef<HTMLUListElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const { pending, reviewed } = queueItems(reviewDocs)
  const items = tab === 'pending' ? pending : reviewed
  const docCount = new Set(pending.map((i) => i.doc.id)).size

  // after a save the item is gone: move to the one that took its place, or back to the heading
  useEffect(() => {
    const at = focusAt.current
    if (at === null) return
    focusAt.current = null
    const nodes = list.current?.querySelectorAll<HTMLElement>('[data-queue-item]')
    const target = nodes && nodes.length > 0 ? nodes[Math.min(at, nodes.length - 1)] : null
    const control = target?.querySelector<HTMLElement>('[data-focus]')
    ;(control ?? target ?? heading.current)?.focus()
  }, [reviewDocs])

  async function save(item: QueueItem, input: ReviewInput) {
    const index = pending.indexOf(item)
    const next = await reviewField(item.doc.id, item.field.field, input)
    focusAt.current = Math.max(0, index)
    applyDocument(next)
    toast(`Review saved for ${fieldLabel(item.field.field)}. It stays marked as not machine-verified.`)
  }

  async function remove(item: QueueItem) {
    applyDocument(await removeReview(item.doc.id, item.field.field))
    toast(`Review removed from ${fieldLabel(item.field.field)}.`)
  }

  return (
    <>
      <header className="page-head">
        <h1 ref={heading} tabIndex={-1}>Review queue</h1>
        <p className="muted-text">
          {pending.length > 0
            ? `${plural(pending.length, 'field')} in ${plural(docCount, 'document')} that VERIX could not verify.`
            : 'Fields VERIX could not verify wait here for a person.'}
        </p>
      </header>
      {error && <p role="alert" className="form-error">{error}</p>}
      {capped && <p className="notice">Showing fields from the {MAX_REVIEW_DOCS} most recent documents that have any. Review these and the rest will appear.</p>}
      <div className="chips" role="group" aria-label="Queue view">
        <button type="button" className="chip-btn" aria-pressed={tab === 'pending'} onClick={() => setTab('pending')}>To review ({pending.length})</button>
        <button type="button" className="chip-btn" aria-pressed={tab === 'reviewed'} onClick={() => setTab('reviewed')}>Reviewed ({reviewed.length})</button>
      </div>
      {loaded && items.length === 0 ? (
        <div className="empty">
          <h2>{tab === 'pending' ? 'Nothing is waiting for you' : 'No reviews yet'}</h2>
          <p className="muted-text">
            {tab === 'pending' ? 'Every field is either verified or already reviewed.' : 'Fields you review will be listed here. They stay marked as not machine-verified.'}
          </p>
          <Link to={{ name: 'library' }} className="btn btn-secondary">Open the library</Link>
        </div>
      ) : (
        <ul className="queue" ref={list}>
          {items.map((item) => (
            <Item key={`${item.doc.id}/${item.field.field}`} item={item} onReview={save} onRemove={remove} />
          ))}
        </ul>
      )}
    </>
  )
}
