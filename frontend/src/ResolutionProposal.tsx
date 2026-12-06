import { useState } from 'react'

export type ResolutionOptions = { total_minor_units: number | null; currency: string | null }
export type Proposal = {
  kind: string
  amount_minor?: number
  currency?: string
  check_in_at?: string
}

const labels: Record<string, string> = {
  review_only: 'Review only',
  full_refund: 'Full refund',
  partial_refund: 'Partial refund',
  travel_credit: 'Travel credit',
  reschedule: 'Reschedule',
}
const decimal = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC',
})

function currencyFormatter(currency: string) {
  return new Intl.NumberFormat('en-GB', { style: 'currency', currency })
}

function minorDigits(currency: string) {
  return currencyFormatter(currency).resolvedOptions().maximumFractionDigits ?? 2
}

export function readProposal(form: FormData) {
  const kind = form.get('proposal_kind')
  if (!kind || kind === 'review_only') return undefined
  if (kind === 'reschedule') return { kind, check_in_at: `${form.get('proposal_check_in')}:00Z` }
  if (kind === 'full_refund') return { kind }
  const digits = Number(form.get('proposal_decimals'))
  const [whole, fraction = ''] = String(form.get('proposal_amount')).split('.')
  return { kind, amount_minor: Number(whole + fraction.padEnd(digits, '0')) }
}

export function proposalDescription(proposal: Proposal | null) {
  if (!proposal || proposal.kind === 'review_only') return labels.review_only
  const label = labels[proposal.kind]
  if (proposal.check_in_at) return `${label} to ${decimal.format(new Date(proposal.check_in_at))} UTC`
  if (!proposal.currency || proposal.amount_minor === undefined) return label
  const amount = proposal.amount_minor / (10 ** minorDigits(proposal.currency))
  return `${label} · ${currencyFormatter(proposal.currency).format(amount)}`
}

export function ResolutionProposal({ options, proposal }: { options: ResolutionOptions; proposal?: Proposal | null }) {
  const [kind, setKind] = useState(proposal?.kind ?? 'review_only')
  const currency = options.currency
  const digits = currency ? minorDigits(currency) : 2
  const monetary = options.total_minor_units !== null && currency
  const hasAmount = kind === 'partial_refund' || kind === 'travel_credit'
  const startingAmount = proposal?.amount_minor === undefined ? undefined
    : (proposal.amount_minor / (10 ** digits)).toFixed(digits)
  return <>
    <label>Simulated resolution
      <select name="proposal_kind" value={kind} onChange={event => setKind(event.target.value)}>
        <option value="review_only">{labels.review_only}</option>
        {monetary && ['full_refund', 'partial_refund', 'travel_credit'].map(key =>
          <option value={key} key={key}>{labels[key]}</option>)}
        <option value="reschedule">{labels.reschedule}</option>
      </select>
    </label>
    {hasAmount && <label>Amount ({currency})
      <input name="proposal_amount" inputMode="decimal" required defaultValue={startingAmount} maxLength={14}
        pattern={digits ? `[0-9]+(?:\\.[0-9]{1,${digits}})?` : '[0-9]+'} />
      <input name="proposal_decimals" type="hidden" value={digits} />
    </label>}
    {kind === 'reschedule' && <label>Proposed check-in (UTC)
      <input name="proposal_check_in" type="datetime-local" required defaultValue={proposal?.check_in_at?.slice(0, 16)} />
    </label>}
  </>
}
