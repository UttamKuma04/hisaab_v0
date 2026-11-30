"""The case file a mediator receives: who, against whom, day by day, and proof it is untouched.

One printable A4 page in the console's ledger style. Every value is escaped: entries carry the
worker's and contractor's own words.
"""

from datetime import UTC, date, datetime
from html import escape

from hisaab.documents.paper import IST, inr, page_head, phone_number
from hisaab.domain.models import Event, EventType, Worker
from hisaab.ledger.balances import balance_for, contractor_key
from hisaab.ledger.chain import first_broken
from hisaab.ledger.views import entry_checks, latest_promise
from hisaab.reminder import case

_CHECK_LABEL = {"verified": "Verified", "needs_review": "Needs review", "reviewed": "Reviewed"}
_KIND_LABEL = {
    "promise": "Promise",
    "says_paid": "Says already paid",
    "dispute": "Disputes the claim",
    "refuses": "Refuses to pay",
    "threat": "Threat",
    "unclear": "No clear answer",
}


def _day(value: str | date) -> str:
    d = date.fromisoformat(value) if isinstance(value, str) else value
    return d.strftime("%-d %b")


def _ist(moment: datetime) -> str:
    return moment.astimezone(IST).strftime("%-d %b %H:%M")


def _entry_rows(events: list[Event], key: str, worker: Worker) -> tuple[str, int, int]:
    checks = entry_checks(events)
    rows, agreed, paid = [], 0, 0
    for e in events:
        if e.type is not EventType.ENTRY_CONFIRMED:
            continue
        x = e.payload["entry"]
        if contractor_key(x["contractor_name"]) != key:
            continue
        agreed += x["agreed_rate"]
        paid += x["paid_amount"]
        check = checks.get(e.hash, {}).get("status")
        label = _CHECK_LABEL.get(check or "", "Demo data" if e.payload.get("seeded") else "Pending")
        site = " · ".join(v for v in (x.get("place"), x.get("work")) if v) or "–"
        rows.append(
            "<tr>"
            f"<td>{escape(_day(x['work_date']))}</td>"
            f"<td class=sans>{escape(site)}</td>"
            f"<td class=r>{inr(x['agreed_rate'])}</td>"
            f"<td class=r>{inr(x['paid_amount'])}</td>"
            f"<td>{escape(_ist(e.created_at))}</td>"
            f"<td class=sans>{escape(label)}</td>"
            f"<td>{e.hash[:12]}</td>"
            "</tr>"
        )
    return "".join(rows), agreed, paid


def _reminder_section(events: list[Event], key: str) -> str:
    blocks = []
    for r in reversed(case.timeline(events)):
        if contractor_key(str(r["contractor"])) != key:
            continue
        placed = str(r.get("called_at") or r["asked_at"])
        when = _ist(datetime.fromisoformat(placed))
        response = r.get("response")
        said = str(r.get("said") or "")
        if isinstance(response, dict):
            label = _KIND_LABEL.get(str(response["kind"]), str(response["kind"]))
            summary = label
            if response.get("amount"):
                summary += f" to pay {inr(int(response['amount']))}"
            if response.get("promised_date"):
                promised = date.fromisoformat(str(response["promised_date"]))
                summary += f" by {promised.strftime('%A %-d %B %Y')}"
            if response.get("confirmed_by_contractor"):
                summary += ", confirmed by the contractor when read back"
            check = r.get("check")
            if check:
                verdict = "matches" if check == "verified" else "needs review"
                summary += f". Independently re-checked against the full call: {verdict}"
            summary += "."
        else:
            summary = str(r.get("reason") or r["status"]).capitalize() + "."
        transcript = f"<div class=said>{escape(said)}</div>" if said else ""
        blocks.append(
            f"<p>Placed {escape(when)} IST, with the worker's recorded consent. The call opened by "
            "stating it was recorded."
            + (" The contractor's words, as transcribed:" if said else "")
            + f"</p>{transcript}<p><strong>Recorded response:</strong> {escape(summary)}</p>"
        )
    if not blocks:
        return ""
    return "<section><h2>2. Reminder calls to the contractor</h2>" + "".join(blocks) + "</section>"


def render_case_file(worker: Worker, contractor: str, events: list[Event]) -> str:
    key = contractor_key(contractor)
    balance = balance_for(events, contractor)
    name = balance.contractor_name if balance else contractor
    rows, agreed, paid = _entry_rows(events, key, worker)
    owed = max(agreed - paid, 0)
    entries = balance.entries if balance else []
    unpaid = sum(1 for e in entries if e.agreed_rate > e.paid_amount)
    rates = {e.agreed_rate for e in entries}
    rate = f"{inr(rates.pop())}/day" if len(rates) == 1 else "varies"
    promise = latest_promise(events, contractor)
    promised = (
        _day(promise["promised_date"])
        if promise and promise["kind"] == "promise" and promise["promised_date"]
        else "–"
    )
    sites = sorted({e.place for e in entries if e.place})
    works = sorted({e.work for e in entries if e.work})
    phone = case.known_phone(events, contractor)
    registered = next((e for e in events if e.type is EventType.WORKER_REGISTERED), None)
    broken = first_broken(events)
    integrity = (
        f"All {len(events)} events in the worker's record are intact."
        if broken is None
        else f"WARNING: the record was altered at event {broken}; entries after it are unproven."
    )
    reminders = _reminder_section(events, key)
    integrity_no = "3" if reminders else "2"
    prepared = datetime.now(UTC).astimezone(IST).strftime("%-d %b %Y, %H:%M IST")
    return f"""{page_head(f"Case file: {worker.name} v. {name}")}
<div class="page">
<header>
  <div><div class="eyebrow">Wage claim · case file</div>
    <h1>{escape(worker.name)} v. {escape(name)}</h1>
    <div style="font-size: 14px; color: #4D4F53">Contractor{(" · " + escape(", ".join(sites))) if sites else ""}{(" · " + escape(", ".join(works))) if works else ""}</div></div>
  <div class="meta"><strong style="color: #0B0B0C; font-size: 22px; font-weight: 800; line-height: 1">हिसाब</strong><span>Prepared {escape(prepared)}</span>
    <span class="mono">Worker {escape(worker.id)}</span></div>
</header>
<div class="strip">
  <div><div class="k">Amount owed</div><div class="v">{inr(owed)}</div></div>
  <div><div class="k">Days unpaid</div><div class="v">{unpaid}</div></div>
  <div><div class="k">Rate agreed</div><div class="v">{escape(rate)}</div></div>
  <div><div class="k">Promised to pay by</div><div class="v">{escape(promised)}</div></div>
</div>
<div class="parties">
  <div><span class="label">Worker</span><strong>{escape(worker.name)}</strong><span class="mono">{escape(phone_number(worker.phone))}</span>
    <span>{"Registered by voice, " + escape(_ist(registered.created_at)) if registered else ""}</span></div>
  <div><span class="label">Contractor</span><strong>{escape(name)}</strong><span class="mono">{escape(phone_number(phone) if phone else "number not given")}</span>
    <span>{"Number given by the worker" if phone else ""}</span></div>
</div>
<section><h2>1. Day-by-day record, as spoken by the worker</h2>
<table><thead><tr><th>Work date</th><th>Site · work</th><th class="r">Agreed</th><th class="r">Paid</th><th>Logged at (IST)</th><th>Check</th><th>Record id</th></tr></thead>
<tbody>{rows or '<tr><td colspan="7" class="sans">No entries for this contractor.</td></tr>'}
<tr class="total"><td class="sans">Total</td><td></td><td class="r">{inr(agreed)}</td><td class="r">{inr(paid)}</td><td colspan="3" class="sans" style="font-weight: 700">Owed: {inr(owed)}</td></tr></tbody></table>
</section>
{reminders}
<section><h2>{integrity_no}. Integrity of this record</h2>
<p>{escape(integrity)} Each record id is the SHA-256 hash of the entry and of the record before it, so no entry can be changed or removed without detection. Chain verified when this file was prepared.</p>
<p style="font-size: 13px; color: #4D4F53">This file supports mediation. For use in court, a certificate under section 63 of the Bharatiya Sakshya Adhiniyam must be signed by the person responsible for the system.</p>
</section>
<footer><span>Prepared by Hisaab from the worker's own voice logs.</span><span class="mono">{escape(worker.name)} v. {escape(name)}</span></footer>
</div></body></html>"""
