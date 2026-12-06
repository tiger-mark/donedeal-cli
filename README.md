# donedealcli

Search DoneDeal properly, by asking Codex or Claude Code.

*Unofficial. Not affiliated with DoneDeal.*

## Why

I use DoneDeal to find stuff to buy, and also just for interest. Its search isn't great. Search "440i" and you often get nothing. Search "40i" or use a wildcard and it doesn't work. Search "CRF" and you won't get all the Honda CRFs for sale.

So I built this. It collects adverts, full descriptions included, into a database on your computer, then searches them however you like. You don't need to learn the commands: ask your coding agent in plain English and it drives the tool for you.

## Install

You need Python 3.9 or newer (`python3 --version`; it's already on most Macs).

```sh
uv tool install git+https://github.com/tiger-mark/donedeal-cli
# or: pipx install git+https://github.com/tiger-mark/donedeal-cli
```

Then teach your agent about it:

```sh
donedealcli install-skill            # Claude Code and Codex
donedealcli install-skill --agent claude
donedealcli install-skill --agent codex
```

That copies a skill file to `~/.claude/skills/` (Claude Code) and/or `~/.agents/skills/` (Codex). Restart your agent and it will pick it up whenever you ask about DoneDeal, from any folder.

<details>
<summary>No uv or pipx?</summary>

```sh
python3 -m pip install --user git+https://github.com/tiger-mark/donedeal-cli
```

Or clone the repo and run `python3 -m donedeal` from inside it. If you run your agent inside the cloned folder, it reads `AGENTS.md` (Codex) or `CLAUDE.md` (Claude Code), so you don't even need the skill.
</details>

## Use it

Ask your agent things like:

- "Find BMWs with a B58 engine under €30,000 on DoneDeal."
- "Show me every 40i for sale, including 340i, 440i and M140i."
- "Find all the Honda CRFs on DoneDeal."
- "Which of the BMWs I collected last week have dropped in price?"
- "Save that search so I can rerun it next week."

The agent collects a broad scope from DoneDeal (for example, every BMW), searches it locally, re-checks the matches are still live, and tells you what it found and what it might have missed.

### Or drive it yourself

```sh
# Collect: a quick bounded look, or everything for one make (slow, resumable)
donedealcli collect 'https://www.donedeal.ie/cars?make=BMW' --max-pages 5
donedealcli scan 'https://www.donedeal.ie/cars?make=BMW'

# Search what you've collected (offline)
donedealcli search --make BMW --contains 40i
donedealcli search --make BMW --engine B58 --allow-inferred --max-price 30000
donedealcli search --category motorbikes --contains crf
donedealcli search --drop-days 30
donedealcli search --make BMW --contains 40i --save my-40i
donedealcli run my-40i

# Check, inspect, review
donedealcli verify 'https://www.donedeal.ie/cars-for-sale/...'
donedealcli history ADVERT_ID
donedealcli status
```

`donedealcli --help` and `donedealcli COMMAND --help` list every option. Output is JSON, which agents read easily.

## How it works

- **Collect** reads DoneDeal's public search result pages and each advert's full page. It reads the data embedded in the page, not the shortened descriptions, so the whole description is searchable.
- **Search** runs locally against everything you've collected. Matching is a plain substring, so `40i` finds `340i`, `440i`, `M140i` and `M240i`.
- **History**: every time an advert is collected again, its price and description are recorded, so you can spot price drops over time.
- Data is stored in `~/.local/share/donedeal/listings.sqlite3`. Change it with `--db` or `DONEDEALCLI_DB`.

## Limits

- **It only knows what it has collected.** Adverts come and go while it runs, so it never claims to have everything. Each collection report says what it covered and what failed.
- **Advert details are seller claims.** An advert that says "B58" might be wrong. `--allow-inferred` adds likely matches by model badge (M140i, 340i…) and labels them as guesses.
- **Weights** only come from adverts that state them, and most don't.
- **It's gentle on DoneDeal by default.** `scan` uses 2 parallel requests about a second apart, so a whole make can take a while. If DoneDeal shows a security check, the tool stops. It never tries to get around it.
- **No valuations.** It finds and tracks adverts; deciding what's a good deal is up to you (and your agent).

Please use it considerately: keep request rates low, and don't republish adverts or sellers' details.

## Development

```sh
git clone https://github.com/tiger-mark/donedeal-cli && cd donedeal-cli
python3 -m unittest discover -s tests -v
```

No dependencies beyond the Python standard library. The tests use made-up adverts, never live data. The agent skill lives in `donedeal/skill/SKILL.md`; `AGENTS.md` has the rules agents follow when working on or with the tool.

## Licence

MIT
