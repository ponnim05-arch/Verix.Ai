import { useRef } from 'react'
import type { ReactNode } from 'react'
import { PageIcon, QrIcon, ReportIcon, SearchIcon, StampIcon } from '../components/Icons'
import { Link } from '../components/Link'

const STEPS = [
  { title: 'Upload your invoice', text: 'One PDF, JPG or PNG. The original PDF gives the best result.' },
  { title: 'VERIX examines its authenticity and document integrity', text: 'It looks inside the file, at the print around each amount, and at whether the invoice agrees with itself.' },
  { title: 'Review the findings and download your report', text: 'You see what was found, where it is on the page, and what to do next.' },
]

const CAN: { icon: ReactNode; title: string; text: string }[] = [
  { icon: <SearchIcon size={24} />, title: 'AI-powered document analysis', text: 'A neural network trained on edited documents looks at the area around each amount, date and number.' },
  { icon: <StampIcon />, title: 'Invoice manipulation detection', text: 'Covered amounts, retyped figures, copied print and totals that do not add up.' },
  { icon: <QrIcon />, title: 'GST and QR verification', text: 'The GSTIN check character, and the e-invoice QR code against what is printed.' },
  { icon: <PageIcon />, title: 'PDF forensic analysis', text: 'Earlier versions, hidden layers, changed fonts and digital signatures inside the file.' },
  { icon: <ReportIcon />, title: 'Evidence-based reports', text: 'A PDF report that lists every check, including those that could not be done.' },
]

export function HomePage() {
  const how = useRef<HTMLHeadingElement>(null)
  const showHow = () => {
    const quiet = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    how.current?.scrollIntoView?.({ block: 'start', behavior: quiet ? 'auto' : 'smooth' })
    how.current?.focus({ preventScroll: true })
  }
  return (
    <>
      <section className="home-hero" aria-labelledby="home-title">
        <div>
          <h1 id="home-title">Verify Your Invoices. Detect Document Manipulation.</h1>
          <p className="lead">VERIX uses AI-powered document analysis and forensic verification to help businesses identify suspicious, altered and potentially fabricated invoices.</p>
          <p className="home-actions">
            <Link to={{ name: 'upload' }} className="btn btn-primary btn-big">Check an Invoice</Link>
            <button type="button" className="btn btn-secondary btn-big" onClick={showHow}>How VERIX Works</button>
          </p>
        </div>
        <Example />
      </section>

      <section className="home-steps" aria-labelledby="steps-title">
        <h2 id="steps-title" ref={how} tabIndex={-1}>How VERIX works</h2>
        <ol>
          {STEPS.map((s) => <li key={s.title}><h3>{s.title}</h3><p>{s.text}</p></li>)}
        </ol>
      </section>

      <section className="home-can" aria-labelledby="can-title">
        <h2 id="can-title">What it checks</h2>
        <ul>
          {CAN.map((c) => <li key={c.title}>{c.icon}<div><h3>{c.title}</h3><p>{c.text}</p></div></li>)}
        </ul>
      </section>

      <p className="home-note">
        VERIX gives you evidence, not proof. It can miss a careful forgery, most often in photos and scans, and it cannot confirm who sent the invoice.
      </p>
    </>
  )
}

const ROWS = [['Steel shelf, 5 tier', '2', '4,500.00', '9,000.00'], ['Delivery and fitting', '1', '1,000.00', '1,000.00']]

// A drawn example of what VERIX shows. The seller and all numbers are made up.
function Example() {
  return (
    <figure className="example">
      <div className="example-page" aria-hidden="true">
        <div className="example-head">
          <div><strong>ABC Traders</strong><span>12 Example Street, Chennai</span><span>GSTIN 33ABCDE1234F1Z5</span></div>
          <div><b>TAX INVOICE</b><span>No. INV-1042</span><span>12 Dec 2026</span></div>
        </div>
        <table>
          <thead><tr><th>Item</th><th>Qty</th><th>Rate</th><th>Amount</th></tr></thead>
          <tbody>{ROWS.map((r) => <tr key={r[0]}>{r.map((c, i) => <td key={i}>{c}</td>)}</tr>)}</tbody>
        </table>
        <dl>
          <div><dt>Subtotal</dt><dd>10,000.00</dd></div>
          <div><dt>CGST 9%</dt><dd>900.00</dd></div>
          <div><dt>SGST 9%</dt><dd>900.00</dd></div>
          <div className="example-total"><dt>Total</dt><dd>₹91,800.00</dd></div>
        </dl>
      </div>
      <figcaption>
        <strong>The total was changed</strong>
        <span className="example-change"><span className="visually-hidden">from </span><del>₹11,800.00</del><span aria-hidden="true">→</span><span className="visually-hidden"> to </span><ins>₹91,800.00</ins></span>
        <span className="example-tag">Example with made-up data</span>
      </figcaption>
    </figure>
  )
}
