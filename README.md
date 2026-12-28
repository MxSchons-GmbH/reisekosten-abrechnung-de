# reisekosten-abrechnung-de

German travel expense reports (Reisekostenabrechnung) from a small trip file: daily meal allowances by the official BMF table, cuts for provided meals, receipts, and a PDF to sign.

This is a calculation aid, not tax advice. Check the result before you use it.

In Claude Code, say "Reisekosten for the Paris trip". The skill collects the facts, asks what is missing, and runs the commands below.

## Setup

You need [uv](https://docs.astral.sh/uv/) and Node.

```bash
git clone https://github.com/MxSchons-GmbH/reisekosten-abrechnung-de.git && cd reisekosten-abrechnung-de
```

```bash
uv sync
```

```bash
npx playwright install chromium-headless-shell
```

```bash
ln -s "$PWD/skill" ~/.claude/skills/reisekosten
```

This works as is on macOS. Elsewhere, set `REISEKOSTEN_CHROME` to the path of `chrome-headless-shell`. Importing a new rate table also needs `pdftotext` (`brew install poppler`).

## Your data stays with you

This repo holds only the tool. Your trips go into a folder of your own, by default `reisekosten-data` next to the repo:

```
reisekosten-data/
  trips/2026/       one file per trip, with receipts/ next to them
  signature.png     optional, for --sign
  notes.md          optional, your standing wishes, read by the skill
  out/              the PDFs
```

```bash
mkdir -p ../reisekosten-data/trips
```

To back it up, use a private repo of your own that only you can read.

## Use

Try it with the made-up trip in `example/`:

```bash
uv run reisekosten check example/trips/2026-03-09-paris-wien.yaml
```

```bash
uv run reisekosten pdf example/trips/2026-03-09-paris-wien.yaml
```

The PDF lands in `out/` next to the `trips` folder. The signature line stays empty, so you can sign by hand. With `--sign`, the tool adds `signature.png` from your folder and today's date (or `--date 2026-03-20`).

Several trips under one Eigenbeleg cover: list the files and add `--eigenbeleg "EIGEN-2026-3" --company "Muster GmbH"`.

## Trip file

```yaml
# A made-up trip. Copy it to start your own.
title: Kundentermine Paris und Wien
traveler: Erika Mustermann
project: Musterprojekt
purpose: "Workshop bei einem Kunden in Paris, danach Fachkonferenz in Wien."

stops:   # first = start, last = end, local times
  - {place: München, country: Deutschland, at: 2026-03-09 07:30}
  - {place: Paris, country: Frankreich, city: Paris, at: 2026-03-09 11:45}
  - {place: Wien, country: Österreich, at: 2026-03-11 18:20}
  - {place: München, country: Deutschland, at: 2026-03-13 20:10}

meals:   # only meals someone else provided
  2026-03-10: [lunch]
  2026-03-12: [breakfast]

costs:   # only what the traveller paid privately
  - {kind: transport, title: Taxi, label: Flughafen zum Hotel, date: 2026-03-09, amount: 24.50}
```

More fields:

```yaml
breaks:                              # private days, both included
  - {first: 2026-03-14, last: 2026-03-15}

costs:
  - kind: lodging                    # lodging, transport or other
    title: Hotel
    label: Two nights
    amount: 210.00
    original: 230.00 USD             # optional
    file: receipts/hotel.pdf         # optional, next to the trip file

paid: 0                              # already reimbursed
```

A single destination may leave out `at`: it then counts as reached on the first day. With more stops, every `at` is required.

Country and city names are the German ones from the table: `uv run reisekosten rates 2026 China`. Add `city: Peking` to a stop for a city's own rate.

Fields for special cases:

| Field | Use |
|---|---|
| `overnight: true` or `false` | required if the trip runs past midnight but is under 24 hours: did the traveller sleep away? |
| `skip_days: [2026-03-03]` | day already claimed in another trip |
| `unlisted: true` (on a stop) | country not in the BMF table |
| `rates_year: 2026` | table for the trip's year not published yet |
| `continues_before: true`, `continues_after: true` | already or still away overnight, for a trip split at the turn of the year |

## New year, new rates

The BMF publishes the table for the next year in late autumn. Download the letter, then:

```bash
uv run reisekosten import-rates 2027 ~/Downloads/bmf-2027.pdf
```

The import stops at names or amounts that look misread, and lists every change from the year before. Compare that list with the bold print in the PDF, since a missing or wrong row can still slip through. Then run `uv run pytest`, and commit `rates/2027.csv`.

The rules and their limits are in [docs/rules.md](docs/rules.md).

## Licence

[MIT](LICENSE)
