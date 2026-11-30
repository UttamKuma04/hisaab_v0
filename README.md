# Hisaab

**आपका काम, आपका हक़।** The work record that pays you.

A construction worker phones in once a day and says, in their own Hindi, who they worked for,
what was agreed and what was paid. Hisaab reads it back, saves it on a "हाँ", and keeps a
tamper-evident record that does two jobs:

- **Wages.** It knows what each contractor owes. With the worker's recorded consent it calls the
  contractor, asks when he will pay, reads the promise back, and tells the worker on their next
  call. A helpline or labour office gets a printable case file with the contractor's own words.
- **Welfare.** It counts distinct days of work. At 90 days in a year the worker can register
  with their state's construction workers' welfare board; Hisaab tells them, asks two questions,
  and prepares the registration packet: a self-certificate built from the days they logged.

## How a call works

```
caller ──▶ LiveKit ──▶ Sarvam saaras:v4 (streaming speech-to-text, server VAD ends the turn)
                         │
                         ▼
               DailyLogCall  (agent/call.py: a state machine with no audio code inside)
                 capture   Sarvam 105B fills the fields; amounts are kept only if heard
                 confirm   keyword fast path, then Jev for anything ambiguous
                 save      append-only, hash-chained event
                 haq       day count, age and school questions, board rules as data
                 remind    which contractor, his number, an informed yes
                         │
                         ▼
               every reply written by code ──▶ Cartesia Sonic (Sarvam Bulbul fallback) ──▶ caller

after the call ──▶ Claude re-checks each entry and contractor answer against the transcript
```

The language models only fill in fields and settle yes-or-no answers. Everything the worker
hears, including every rupee figure, is written by code in Hindi words, and an amount the model
extracts is dropped unless the caller can be heard saying it.

## Layout

```
src/hisaab/
  agent/        LiveKit worker, the daily-log call, after-call checks
  reminder/     the contractor call: policy, dispatch, script, response parsing
  understand/   extraction (Sarvam), yes/no decisions (Jev), verification (Claude)
  speech/       everything spoken: readbacks, numbers, dates, names, phone numbers
  haq/          welfare-board rules (Delhi) and a worker's standing
  ledger/       append-only SQLite store, hash chain, balances, the remote ledger client
  documents/    the case file and the registration packet (printable HTML)
  api/          FastAPI: the talk demo, the partner console, the agent's internal API
  domain/       models and event types
tests/          the whole conversation, end to end, with stand-in models
scripts/        seeding, simulated calls with real audio, live model checks
deploy/         image for the web app and the EC2 boot script
```

## Run it with Docker

```bash
docker compose up
```

Open http://localhost:8000. No keys are needed: the talk page, the demo worker's record, the
registration packet (`/api/talk/packet`) and the partner console (`/console`, password
`hisaab-demo`) all work. Voice calls need the keys in `.env.example`; put them in `.env` and run
`docker compose --profile voice up` to start the voice agent as well.

## Run it locally

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/). Copy `.env.example` to `.env` and
fill in the keys.

```bash
uv sync
uv run python scripts/seed_demo.py --contractor Uttam   # demo worker at 89 days, ₹2,500 owed
uv run hisaab-api                                        # talk page and console on :8000
uv run hisaab-agent dev                                  # the voice agent, on LiveKit Cloud
```

Open http://localhost:8000 and start a call. The console is at `/console`, signed in with
`CONSOLE_PASSWORD`.

| Command | What it does |
|---|---|
| `uv run python scripts/sim_call.py [--haq \| --name]` | A real-audio call through LiveKit with a synthetic worker; prints both sides and turn timing |
| `uv run python scripts/sim_reminder.py` | The whole reminder with real audio: the worker asks, a simulated contractor answers, the worker hears it. No phone rings |
| `uv run python scripts/text_call.py [--script haq]` | A call in text against the real models and ledger |
| `uv run python scripts/smoke_understand.py` | Live check of extraction, decisions and verification |
| `uv run hisaab-remind` | Places due reminder calls through the SIP trunk |
| `uv run hisaab-recheck` | Verifies any confirmed entry that has no check yet |

## Tests

```bash
uv run pytest
uv run ruff check . && uv run pyright
```

## Deploy

Two pieces:

- **The voice agent** runs on LiveKit Cloud. Create it once with `lk agent create`, which
  writes `livekit.toml`, then `lk agent deploy --secrets-file <env file> .`. Set `API_URL`
  and `SERVICE_TOKEN` so it writes to the deployed ledger.
- **The web app and ledger** run as one container (`deploy/api.Dockerfile`) on a small EC2
  instance behind Caddy. `deploy/ec2-user-data.sh` boots it: it reads the app's environment
  from SSM Parameter Store (`/hisaab-demo/api-env`), installs a `hisaab-up` command that pulls
  and restarts the image, and schedules `hisaab-remind` and `hisaab-recheck`.

The SQLite ledger lives only on the instance's disk and is reachable only through the API.

## Rules and sources

Welfare-board rules and benefit amounts are in `src/hisaab/haq/board.py`, with the board's
pages and the date they were checked. Hisaab explains and prepares; the board decides.
