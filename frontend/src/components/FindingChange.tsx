import type { Finding } from '../apitypes'

// Only the file's own past shows what stood there before; every other check compares the page with something else on it.
const isTrace = (f: Finding) => ['pdf_history', 'pdf_overlay', 'pdf_annotations'].includes(f.check)

export function FindingChange({ finding: f }: { finding: Finding }) {
  if (!f.before || !f.after) return null
  if (!isTrace(f)) return <p className="finding-change">expected {f.before}, page says <strong>{f.after}</strong></p>
  return <p className="finding-change"><span className="visually-hidden">Before: </span><del>{f.before}</del> <span aria-hidden="true">→</span> <span className="visually-hidden">now: </span><ins>{f.after}</ins></p>
}
