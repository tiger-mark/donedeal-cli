---
name: donedealcli
description: Search DoneDeal.ie vehicle adverts (cars, motorbikes) with the donedealcli command, beyond what DoneDeal's own search can do. Use when the user wants to find, filter, compare or track vehicles for sale on DoneDeal, e.g. "find a 40i under €30k", "every Honda CRF for sale", "BMWs with a B58", "what's dropped in price this month". Not for other marketplaces or for valuing vehicles.
---

# Searching DoneDeal with donedealcli

`donedealcli` collects DoneDeal adverts into a local SQLite database, then searches them offline. All output is JSON. It exists because DoneDeal's own keyword search misses things: "440i" or "40i" doesn't find every matching car, and "CRF" doesn't find every Honda CRF.

If `donedealcli --version` fails, tell the user to install it:
`uv tool install git+https://github.com/tiger-mark/donedeal-cli` (or `pipx install git+https://github.com/tiger-mark/donedeal-cli`).

## Workflow

1. **Check what's stored:** `donedealcli status`. Note how fresh the data is and what scope the last collection covered.
2. **Collect a broad scope**, filtering by category and make on DoneDeal, not by keyword. Keyword-filtering upstream is exactly what misses adverts.
   - Quick look: `donedealcli collect 'https://www.donedeal.ie/cars?make=BMW' --max-pages 5 --max-listings 150`
   - Everything for one make: `donedealcli scan 'https://www.donedeal.ie/cars?make=BMW'`. This can take a long time (a popular make is roughly 9,000 adverts). Tell the user before starting, and run it in the background if you can. Rerunning the same command resumes.
   - Confirm a filter URL works on DoneDeal before relying on it. Use real URLs from the site; don't guess parameters.
3. **Search locally** (no network), translating the user's request into flags:
   - `--contains 40i` substring match on title and full description (so `40i` also matches `340i`, `M140i`, `M240i`). Add `--description-only` to skip titles.
   - `--make BMW`, `--category cars|motorbikes`, `--max-price 30000` (EUR, strictly below; adverts without a price are excluded)
   - `--engine B58` matches adverts that mention it. Add `--allow-inferred` to include likely badges (M140i, 340i…), which are labelled `inferred`.
   - `--max-weight 160` uses advert-stated kg only; most adverts don't state weight.
   - `--drop-days 30` shows price drops observed within 30 days. It needs two collections in that window.
   - `--fresh-days N` / `--include-stale` controls how recently an advert must have been seen (default 7 days).
   - `--save NAME` stores the criteria; `donedealcli run NAME` reruns them; `donedealcli saved` lists them.
4. **Verify before presenting** anything as currently for sale: `donedealcli verify URL [URL…]`. A failed verify means *unverified*, not sold.
5. **Report** each match with title, price and currency, URL, when it was last seen, and its `match_evidence`.

## Rules

- Never say "all", "every" or "everything on DoneDeal". Results only cover what was collected. State the scope, page and advert limits, and any failures from the collection report. `complete` is always false, deliberately.
- Engine codes, weights and specs in adverts are **seller claims**. `inferred` matches are candidates only: the user should check year, generation and VIN.
- If DoneDeal returns a security check, 403 or 429, stop. Don't retry in a loop, don't bypass it, don't raise `--workers`. Tell the user and suggest trying later.
- Keep request volume modest. Prefer `collect` with limits for quick questions; use `scan` only when the user wants the full picture.
- `history ID` shows every observation of one advert, including price changes.
- No valuations or "bargain scores". You may discuss prices using the evidence, but say that's your judgement.
