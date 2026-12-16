import { attemptLabel, CHECK_LABELS, failingFields, fieldLabel, plural, sortValidations, statusLabel } from '../lib/fields'
import type { FieldRecord, Validation } from '../types'
import { CheckIcon, CrossIcon, MinusIcon } from './Icons'

const SEVERITY: Record<Validation['severity'], string> = { error: 'Error', warning: 'Warning', info: 'Info' }

const STATUS_ICON = { passed: CheckIcon, failed: CrossIcon, not_applicable: MinusIcon }

// A failed check only counts as failed for a field that is itself a cause; for the others it just covers them.
function notCause(v: Validation, field?: string): boolean {
  return field !== undefined && v.status === 'failed' && !failingFields(v).includes(field)
}

function Header({ validation: v, forField }: { validation: Validation; forField?: string }) {
  const other = notCause(v, forField)
  const Icon = other ? MinusIcon : STATUS_ICON[v.status]
  return (
    <>
      <span className={`check-status check-${other ? 'other' : v.status}`}>
        <Icon />
        {other ? 'Failed for another field' : CHECK_LABELS[v.status]}
      </span>
      <h3 className="validation-label">{v.label}</h3>
      <span className="validation-severity">Severity: {SEVERITY[v.severity]}</span>
    </>
  )
}

function Body({ validation: v, fields, forField }: { validation: Validation; fields: FieldRecord[]; forField?: string }) {
  const causes = failingFields(v)
  // what came of each attempt, as the server words it; an older payload only names the methods tried
  const tried = v.tried && v.tried.length > 0 ? v.tried : (v.attempted ?? []).map(attemptLabel)
  const involved = fields.filter((f) => v.fields.includes(f.field))
  return (
    <dl className="validation-body">
      <dt>What was read</dt>
      <dd>
        <ul className="validation-actual">
          {v.fields.map((name) => {
            const value = v.actual[name]
            return (
              <li key={name}>
                <span className="muted-text">{fieldLabel(name)}</span>{' '}
                {value ? <code className="mono">{value}</code> : <span className="value-missing">Not read</span>}
              </li>
            )
          })}
        </ul>
      </dd>
      <dt>Expected</dt>
      <dd>{v.expected}</dd>
      <dt>Why</dt>
      <dd>{v.reason}</dd>
      {causes.length > 0 && (
        <>
          <dt>Caused by</dt>
          <dd>
            {causes.map(fieldLabel).join(', ')}
            {notCause(v, forField) && forField !== undefined && ` (${fieldLabel(forField)} is only covered by this check. This field is not the cause.)`}
          </dd>
        </>
      )}
      <dt>What the agent did</dt>
      <dd>{v.suggestion}</dd>
      <dt>Recovery</dt>
      <dd>{tried.length > 0 ? `Tried: ${tried.join(', ')}` : 'No recovery was attempted.'}</dd>
      {involved.length > 0 && (
        <>
          <dt>Current state</dt>
          <dd>
            <ul className="validation-states">
              {involved.map((f) => (
                <li key={f.field}>
                  <span className="muted-text">{fieldLabel(f.field)}</span> {statusLabel(f)}
                </li>
              ))}
            </ul>
          </dd>
        </>
      )}
    </dl>
  )
}

// One check explained in plain words: what was read, what the rule expects, why it passed or failed, what to do next.
export function ValidationDetails({ validation, fields = [], forField }: { validation: Validation; fields?: FieldRecord[]; forField?: string }) {
  return (
    <article className={`validation validation-${notCause(validation, forField) ? 'other' : validation.status}`}>
      <header className="validation-head">
        <Header validation={validation} forField={forField} />
      </header>
      <Body validation={validation} fields={fields} forField={forField} />
    </article>
  )
}

// The document's checks, failed ones first and open; passed ones stay closed until asked for.
export function ValidationChecks({ validations, fields }: { validations: Validation[]; fields: FieldRecord[] }) {
  if (validations.length === 0) return null
  const sorted = sortValidations(validations)
  const failed = validations.filter((v) => v.status === 'failed').length
  const passed = validations.filter((v) => v.status === 'passed').length
  return (
    <section className="panel validation-checks" aria-labelledby="checks-title">
      <div className="panel-head">
        <h2 id="checks-title">Validation checks</h2>
        <p className="muted-text">{failed} failed, {passed} passed{validations.length - failed - passed > 0 && `, ${validations.length - failed - passed} not applicable`} ({plural(validations.length, 'check')})</p>
      </div>
      <div className="validation-list">
        {sorted.map((v) => (
          <details key={v.rule} className={`validation validation-${v.status}`} open={v.status === 'failed'}>
            <summary className="validation-head">
              <Header validation={v} />
            </summary>
            <Body validation={v} fields={fields} />
          </details>
        ))}
      </div>
    </section>
  )
}
