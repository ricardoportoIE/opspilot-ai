export type DecisionFacts = {
  rationale: string
  rate_plan: string
  reservation_status: string
  check_in_at: string
  property_timezone: string
  minutes_until_check_in: number
  refund_notice_hours: number | null
}

function duration(minutes: number) {
  if (minutes === 0) return 'Check-in is due within a minute'
  if (minutes < 0) return 'Check-in time has passed'
  const hours = Math.floor(minutes / 60)
  const remainder = minutes % 60
  return [hours && `${hours} h`, remainder && `${remainder} min`].filter(Boolean).join(' ')
}

export function DecisionDetails({ facts }: { facts: DecisionFacts }) {
  const time = new Intl.DateTimeFormat('en-GB', {
    dateStyle: 'medium', timeStyle: 'short', timeZone: facts.property_timezone,
  }).format(new Date(facts.check_in_at))
  return <section aria-label="Decision details">
    <h3>Decision details</h3>
    <p>{facts.rationale}</p>
    <dl className="request-details">
      <div><dt>Rate plan</dt><dd>{facts.rate_plan}</dd></div>
      <div><dt>Reservation status</dt><dd>{facts.reservation_status}</dd></div>
      <div><dt>Check-in</dt><dd><time dateTime={facts.check_in_at}>{time}</time> ({facts.property_timezone})</dd></div>
      <div><dt>Time until check-in</dt><dd>{duration(facts.minutes_until_check_in)}</dd></div>
      {facts.refund_notice_hours !== null && <div>
        <dt>Minimum notice for standard refund</dt><dd>{facts.refund_notice_hours} hours</dd>
      </div>}
    </dl>
  </section>
}
