# donedealcli: notes for agents

## Using the tool to answer a vehicle search

Follow `donedeal/skill/SKILL.md`: the workflow (status → collect a broad scope → search locally → verify → report) and its rules. Run it as `donedealcli …` if installed, otherwise `python3 -m donedeal …` from this folder.

The rules that matter most:

- Never present results as "all" or "every" advert on DoneDeal. Report the collection scope, limits and failures. `complete` is always false.
- Engine codes, weights and specs are seller claims; `inferred` matches are candidates only.
- Run `verify` on a URL before calling the advert current. A failed verify is "unverified", not "sold".
- On a security check, 403 or 429: stop and tell the user. No retries in a loop, no bypassing, no raising `--workers`.
- No valuations or bargain scores.

## Working on the code

- Python 3.9+, standard library only. Don't add dependencies without a concrete need.
- Run `python3 -m unittest discover -s tests -v` after any logic change.
- Tests use synthetic adverts only. Never commit real collected data, scan checkpoints or databases: adverts contain sellers' descriptions and sometimes contact details. `.gitignore` covers the usual paths.
- Keep the defaults polite (`scan`: 2 workers, 1s delay). Never add security-check bypasses or automatic retry loops.
- No other marketplaces, notifications, dashboards or automated valuations in v1.
- If you change commands or flags, update `README.md` and `donedeal/skill/SKILL.md` to match.
