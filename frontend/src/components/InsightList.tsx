import type { Insight } from '../apitypes'

const MARKS = { up: { sign: '↑', word: 'Up' }, down: { sign: '↓', word: 'Down' }, note: { sign: '·', word: '' } }

// Sentences VERIX worked out from the figures. An arrow is not good or bad: rising purchases are neither.
export function InsightList({ insights }: { insights: Insight[] }) {
  return (
    <ul className="insights">
      {insights.map((i) => (
        <li key={i.text} className={`insight-${i.tone}`}>
          <span className="insight-mark" aria-hidden="true">{MARKS[i.tone].sign}</span>
          <span>{MARKS[i.tone].word && <span className="visually-hidden">{MARKS[i.tone].word}: </span>}{i.text}</span>
        </li>
      ))}
    </ul>
  )
}
