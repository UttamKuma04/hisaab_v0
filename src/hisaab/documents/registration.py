"""The welfare-board registration packet: what to take, the 90-day certificate, and the proof.

The board accepts the worker's own signed self-certificate of 90 days' employment when no
employer or union will certify it. Hisaab drafts that certificate from the days the worker
logged, and attaches the day-by-day record with its record ids so anyone can check it.
"""

from datetime import UTC, date, datetime
from html import escape

from hisaab.documents.paper import IST, inr, page_head, phone_number
from hisaab.domain.models import Event, Worker
from hisaab.haq.board import CHECKED_ON, SOURCE_RULES, SOURCE_SCHEMES
from hisaab.haq.progress import Standing
from hisaab.ledger.chain import first_broken

_STATUS = {
    "registered": "Registered",
    "ready_to_register": "Ready to register",
    "building_days": "Building work days",
    "not_eligible_age": "Outside the age limit",
}

_EXTRA_CSS = """
  .docs { display: flex; flex-direction: column; border-top: 3px solid #0B0B0C; border-bottom: 1px solid #D3D4D0; }
  .docs > div { display: grid; grid-template-columns: 96px 1fr; gap: 12px; padding: 10px 14px; font-size: 14px; }
  .docs > div + div { border-top: 1px solid #E4E5E1; }
  .tag { font-family: "Red Hat Mono", monospace; font-size: 11px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; }
  .tag.ok { color: #1D6A44; } .tag.bring { color: #8A4B00; }
  .cert { border: 3px solid #0B0B0C; padding: 20px 22px; display: flex; flex-direction: column; gap: 12px; font-size: 14px; }
  .cert p { margin: 0; color: #0B0B0C; }
  .sign { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 24px; padding-top: 28px; font-size: 12px; color: #4D4F53; }
  .sign div { border-top: 1px solid #0B0B0C; padding-top: 4px; }
  .mine { color: #1D6A44; font-weight: 600; }
  @media (max-width: 640px) { .docs > div { grid-template-columns: 1fr; gap: 2px; } .sign { grid-template-columns: 1fr; } }
"""


def _docs(standing: Standing) -> str:
    missing = set(standing.missing_documents)
    rows = []
    for d in standing.board.documents:
        if d.id == "work" and d.id not in missing:
            tag, note = (
                '<span class="tag ok">Prepared</span>',
                "Self-certificate below, from the worker's own record. Sign it.",
            )
        elif d.id in missing:
            tag, note = '<span class="tag bring">Bring</span>', d.accepted_en
        else:
            tag, note = '<span class="tag ok">Have it</span>', d.accepted_en
        rows.append(
            f"<div>{tag}<div><strong>{escape(d.name_en)}</strong> "
            f'<span lang="hi">({escape(d.name_hi)})</span><br>'
            f'<span style="color: #4D4F53">{escape(note)}</span></div></div>'
        )
    return f'<div class="docs">{"".join(rows)}</div>'


def _benefits(standing: Standing) -> str:
    mine = {b.id for b in standing.benefits() if b.applies_when}
    rows = []
    for b in standing.board.benefits:
        name = escape(b.name_en) + (
            ' <span class="mine">· likely for this worker</span>' if b.id in mine else ""
        )
        rows.append(
            f'<tr><td class="sans">{name}</td><td class="r">{escape(b.amount_en)}</td>'
            f'<td class="sans">{escape(b.condition_en)}</td></tr>'
        )
    return "".join(rows)


def _days(standing: Standing, events: list[Event]) -> str:
    logged = {}
    for e in events:
        entry = e.payload.get("entry")
        if isinstance(entry, dict):
            logged[str(entry.get("work_date"))] = e
    rows = []
    for n, entry in enumerate(standing.work_days, start=1):
        event = logged.get(entry.work_date.isoformat())
        site = " · ".join(v for v in (entry.place, entry.work) if v) or "–"
        rows.append(
            f"<tr><td>{n}</td><td>{entry.work_date.strftime('%-d %b %Y')}</td>"
            f'<td class="sans">{escape(entry.contractor_name)}</td><td class="sans">{escape(site)}</td>'
            f"<td>{event.hash[:12] if event else '–'}</td></tr>"
        )
    return "".join(rows)


def render_packet(worker: Worker, events: list[Event], standing: Standing, today: date) -> str:
    board = standing.board
    first = standing.work_days[0].work_date if standing.work_days else today
    last = standing.work_days[-1].work_date if standing.work_days else today
    contractors = sorted({e.contractor_name for e in standing.work_days})
    broken = first_broken(events)
    integrity = (
        f"All {len(events)} events in the worker's record are intact."
        if broken is None
        else f"WARNING: the record was altered at event {broken}; entries after it are unproven."
    )
    prepared = datetime.now(UTC).astimezone(IST).strftime("%-d %b %Y, %H:%M IST")
    age = f"{standing.profile.age} years" if standing.profile.age is not None else "not yet told"
    status = _STATUS[standing.status]
    days_colour = "#1D6A44" if standing.has_days else "#8A4B00"
    return f"""{page_head(f"Registration packet: {worker.name}", _EXTRA_CSS)}
<div class="page">
<header>
  <div><div class="eyebrow">Construction worker registration · packet</div>
    <h1>{escape(worker.name)}</h1>
    <div style="font-size: 14px; color: #4D4F53">For the {escape(board.name_en)}</div></div>
  <div class="meta"><strong style="color: #0B0B0C; font-size: 22px; font-weight: 800; line-height: 1">हिसाब</strong><span>Prepared {escape(prepared)}</span>
    <span class="mono">{escape(phone_number(worker.phone))}</span></div>
</header>
<div class="strip">
  <div><div class="k">Work days, last 12 months</div><div class="v" style="color: {days_colour}">{standing.days} / {standing.needed}</div></div>
  <div><div class="k">Status</div><div class="v" style="font: 700 17px/1.3 'Mukta', sans-serif; padding-top: 4px">{escape(status)}</div></div>
  <div><div class="k">First registration fee</div><div class="v">{inr(board.first_fee)}</div></div>
  <div><div class="k">Age</div><div class="v" style="font: 700 17px/1.3 'Mukta', sans-serif; padding-top: 4px">{escape(age)}</div></div>
</div>
<section><h2>1. What to take to the board</h2>
{_docs(standing)}
<p>Fee {inr(board.first_fee)} for registration, then {inr(board.renewal_fee)} a year to renew; renewal also needs {board.min_days} days of work in the year. Age {board.min_age} to {board.max_age}.</p>
</section>
<section><h2>2. Self-certificate of {board.min_days} days' employment (draft)</h2>
<div class="cert">
  <p>I, <strong>{escape(worker.name)}</strong>, mobile {escape(phone_number(worker.phone))}, declare that I have worked as a building and construction worker for <strong>{standing.days} days</strong> in the twelve months before {today.strftime("%-d %B %Y")}, between {first.strftime("%-d %B %Y")} and {last.strftime("%-d %B %Y")}, for {escape(", ".join(contractors) or "–")}. The days are listed in section 4 of this packet, as I recorded them each day by voice.</p>
  <p>I declare that the above is true to the best of my knowledge.</p>
  <div class="sign"><div>Signature or thumb impression</div><div>Date</div><div>Place</div></div>
</div>
<p style="font-size: 13px; color: #4D4F53">Copy onto the board's prescribed self-certificate form if the office asks for it. The board accepts a self-certificate when no employer or registered union certifies the days.</p>
</section>
<section><h2>3. What registration can bring</h2>
<table><thead><tr><th>Benefit</th><th class="r">Amount</th><th>Who and when</th></tr></thead><tbody>{_benefits(standing)}</tbody></table>
<p style="font-size: 13px; color: #4D4F53">From the board's published schemes, checked {CHECKED_ON}. Amounts can change; the board decides each claim.</p>
</section>
<section><h2>4. The {standing.days} days, as logged by the worker</h2>
<table><thead><tr><th>#</th><th>Work date</th><th>Contractor</th><th>Site · work</th><th>Record id</th></tr></thead>
<tbody>{_days(standing, events) or '<tr><td colspan="5" class="sans">No work logged yet.</td></tr>'}</tbody></table>
</section>
<section><h2>5. Integrity and sources</h2>
<p>{escape(integrity)} Each record id is the SHA-256 hash of the entry and of the record before it, so no day can be added later, changed or removed without detection.</p>
<p style="font-size: 13px; color: #4D4F53">Rules: {escape(SOURCE_RULES)}<br>Schemes: {escape(SOURCE_SCHEMES)}</p>
</section>
<footer><span>Prepared by Hisaab from the worker's own voice logs. Hisaab is not the board.</span><span class="mono">{escape(worker.id)}</span></footer>
</div></body></html>"""
