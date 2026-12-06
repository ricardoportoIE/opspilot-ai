export type DecisionFacts = {
  rationale: string
  rate_plan: string
  reservation_status: string
  check_in_at: string
  property_timezone: string
  minutes_until_check_in: number
  refund_notice_hours: number | null
}
export type PmsDetails = {
  source: 'fixture' | 'opera_cloud'
  last_synced_at: string | null
  can_refresh: boolean
}

function duration(minutes: number) {
  if (minutes === 0) return 'Check-in is due within a minute'
  if (minutes < 0) return 'Check-in time has passed'
  const hours = Math.floor(minutes / 60)
  const remainder = minutes % 60
  return [hours && `${hours} h`, remainder && `${remainder} min`].filter(Boolean).join(' ')
}

export function DecisionDetails({ facts, pms, busy, onRefresh }: {
  facts: DecisionFacts
  pms: PmsDetails | null
  busy: boolean
  onRefresh: () => void
}) {
  const date = new Intl.DateTimeFormat('en-GB', {
    dateStyle: 'medium', timeStyle: 'short', timeZone: facts.property_timezone,
  })
  return <section aria-label="Decision details">
    <h3>Decision details</h3>
    <p>{facts.rationale}</p>
    <dl className="request-details">
      <div><dt>Rate plan</dt><dd>{facts.rate_plan}</dd></div>
      <div><dt>Reservation status</dt><dd>{facts.reservation_status}</dd></div>
      <div><dt>Check-in</dt><dd><time dateTime={facts.check_in_at}>{date.format(new Date(facts.check_in_at))}</time> ({facts.property_timezone})</dd></div>
      <div><dt>Time until check-in</dt><dd>{duration(facts.minutes_until_check_in)}</dd></div>
      {facts.refund_notice_hours !== null && <div>
        <dt>Minimum notice for standard refund</dt><dd>{facts.refund_notice_hours} hours</dd>
      </div>}
      {pms && <>
        <div><dt>PMS connection</dt><dd>{pms.source === 'fixture' ? 'Simulated PMS' : 'OPERA Cloud'}</dd></div>
        <div><dt>Last synchronised</dt><dd>{pms.last_synced_at
          ? <time aria-label="Last synchronised" dateTime={pms.last_synced_at}>{date.format(new Date(pms.last_synced_at))}</time>
          : 'Never synchronised'}</dd></div>
      </>}
    </dl>
    {pms?.can_refresh && <button className="secondary" disabled={busy} onClick={onRefresh}>Refresh from PMS</button>}
  </section>
}
