import { Link } from '../components/Link'

const STEPS = [
  { title: 'Upload your invoice', text: 'One PDF, JPG or PNG. The original PDF gives the best result.' },
  { title: 'VERIX checks it', text: 'It looks for signs of editing and checks that the amounts add up. This takes a few seconds.' },
  { title: 'See the result', text: 'You see what was found, where it is on the page, and what to do next.' },
]

export function HomePage() {
  return (
    <>
      <section className="home-hero" aria-labelledby="home-title">
        <div>
          <h1 id="home-title">Find out if an invoice was changed <em>before you pay</em></h1>
          <p className="lead">Upload an invoice and VERIX looks for signs of editing, wrong totals and unusual details. No account and no setup needed.</p>
          <Link to={{ name: 'upload' }} className="btn btn-primary btn-big">Check Your Invoice</Link>
        </div>
        <Example />
      </section>

      <section className="home-steps" aria-labelledby="steps-title">
        <h2 id="steps-title">How it works</h2>
        <ol>
          {STEPS.map((s) => <li key={s.title}><h3>{s.title}</h3><p>{s.text}</p></li>)}
        </ol>
      </section>

      <p className="home-note">
        VERIX gives you evidence, not proof. It can miss a careful forgery, most often in photos and scans, and it cannot confirm who sent the invoice.
      </p>
    </>
  )
}

// A drawn example of what a result looks like. It is not a real invoice.
function Example() {
  return (
    <figure className="example">
      <div className="example-page" aria-hidden="true">
        <p className="example-head"><strong>INVOICE</strong><span>ABC Traders</span></p>
        <div className="example-lines"><i /><i /><i /></div>
        <dl>
          <div><dt>Steel shelf</dt><dd>₹3,000</dd></div>
          <div><dt>Delivery</dt><dd>₹200</dd></div>
          <div className="example-total"><dt>Total</dt><dd>₹8,200</dd></div>
        </dl>
      </div>
      <figcaption>
        <span className="example-tag">Example</span>
        <strong>The total was changed</strong>
        <span className="example-change"><span className="visually-hidden">from </span><del>₹3,200</del><span aria-hidden="true">→</span><span className="visually-hidden"> to </span><ins>₹8,200</ins></span>
      </figcaption>
    </figure>
  )
}
