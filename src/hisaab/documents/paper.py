"""The printed-paper look shared by the case file and the registration packet."""

from html import escape
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

FONTS = (
    "https://fonts.googleapis.com/css2?family=Mukta:wght@400;500;600;700;800"
    "&family=Red+Hat+Mono:wght@400;600&display=swap"
)

# The console's Hindi-notice look on paper: black ink, heavy rules, one cobalt accent.
CSS = """  @page { size: A4; margin: 14mm; }
  body { margin: 0; background: #E7E8E4; color: #0B0B0C; font: 15px/1.5 "Mukta", sans-serif; }
  .page { max-width: 794px; margin: 24px auto; background: #FFFFFF; padding: 56px; box-sizing: border-box; display: flex; flex-direction: column; gap: 24px; }
  header { display: flex; justify-content: space-between; gap: 24px; border-bottom: 3px solid #0B0B0C; padding-bottom: 16px; flex-wrap: wrap; }
  .eyebrow { font-family: "Red Hat Mono", monospace; font-size: 12px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: #1C3FCB; }
  h1 { margin: 4px 0; font-size: 36px; font-weight: 800; line-height: 1.1; letter-spacing: -0.01em; }
  h2 { margin: 0; font-size: 18px; font-weight: 800; }
  section { display: flex; flex-direction: column; gap: 8px; }
  section p { margin: 0; font-size: 14px; color: #2F3134; }
  .meta { text-align: right; font-size: 13px; color: #4D4F53; display: flex; flex-direction: column; gap: 2px; }
  .strip { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); border-top: 3px solid #0B0B0C; border-bottom: 1px solid #D3D4D0; }
  .strip > div { padding: 12px 14px; }
  .strip > div:first-child { padding-left: 0; }
  .strip > div + div { border-left: 1px solid #D3D4D0; }
  .k { font-family: "Red Hat Mono", monospace; font-size: 11px; letter-spacing: .06em; text-transform: uppercase; color: #4D4F53; }
  .v { font-family: "Red Hat Mono", monospace; font-size: 22px; font-weight: 600; }
  .parties { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px; font-size: 14px; }
  .parties div { display: flex; flex-direction: column; gap: 2px; }
  .label { font-family: "Red Hat Mono", monospace; font-size: 11px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: #4D4F53; }
  .mono { font-family: "Red Hat Mono", monospace; }
  table { width: 100%; border-collapse: collapse; font: 13px "Red Hat Mono", monospace; }
  th { text-align: left; font: 600 11px "Red Hat Mono", monospace; letter-spacing: .06em; text-transform: uppercase; border-bottom: 2px solid #0B0B0C; padding: 6px 8px; }
  td { padding: 6px 8px; border-bottom: 1px solid #E4E5E1; }
  th:first-child, td:first-child { padding-left: 0; }
  .r { text-align: right; }
  .sans { font-family: "Mukta", sans-serif; }
  tr.total td { border-bottom: none; border-top: 2px solid #0B0B0C; padding-top: 8px; font-weight: 600; }
  .said { border-top: 2px solid #0B0B0C; background: #F3F4F1; padding: 12px 14px; font-family: "Mukta", sans-serif; font-size: 15px; white-space: pre-line; }
  footer { border-top: 3px solid #0B0B0C; padding-top: 12px; display: flex; justify-content: space-between; gap: 16px; font-size: 12px; color: #4D4F53; }
  .print { max-width: 794px; margin: 24px auto 0; display: flex; justify-content: flex-end; }
  .print button { min-height: 46px; padding: 0 18px; border: 2px solid #0B0B0C; background: #0B0B0C; color: #FFF; font: 700 16px "Mukta", sans-serif; cursor: pointer; }
  @media print { body { background: #FFF; } .page { margin: 0; padding: 0; max-width: none; } .print { display: none; } }
  @media (max-width: 640px) { .page { padding: 24px 16px; margin: 0; } .strip { grid-template-columns: repeat(2, minmax(0, 1fr)); } .strip > div:nth-child(3) { border-left: none; padding-left: 0; } .parties { grid-template-columns: 1fr; } table { display: block; overflow-x: auto; } }
"""


def inr(amount: int) -> str:
    """₹ with Indian digit grouping: 7700 -> ₹7,700, 150000 -> ₹1,50,000."""
    digits = str(amount)
    if len(digits) <= 3:
        return f"₹{digits}"
    head, tail = digits[:-3], digits[-3:]
    pairs = [head[max(i - 2, 0) : i] for i in range(len(head), 0, -2)][::-1]
    return f"₹{','.join(pairs)},{tail}"


def phone_number(number: str) -> str:
    """+919812345678 -> +91 98123 45678, the way an Indian number is written."""
    if number.startswith("+91") and len(number) == 13:
        return f"+91 {number[3:8]} {number[8:]}"
    return number


def page_head(title: str, extra_css: str = "") -> str:
    """Doctype to the opening body tag, with the print button."""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="{FONTS}" rel="stylesheet">
<style>
{CSS}{extra_css}
</style></head><body>
<div class="print"><button type="button" onclick="window.print()">Print or save as PDF</button></div>"""
