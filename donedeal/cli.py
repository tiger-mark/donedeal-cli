import argparse
import json
import os
import shutil
import sqlite3
from pathlib import Path
from . import __version__
from .fullscan import scan
from .research import collect, search
from .source import Client, parse_listing
from .store import Store

DATA_DIR = Path.home() / '.local/share/donedeal'
DEFAULT_DB = os.environ.get('DONEDEALCLI_DB') or os.environ.get('DD_DATABASE') or str(DATA_DIR / 'listings.sqlite3')
SKILL_SOURCE = Path(__file__).parent / 'skill' / 'SKILL.md'
SKILL_TARGETS = {
    'claude': Path.home() / '.claude/skills/donedealcli/SKILL.md',
    'codex': Path.home() / '.agents/skills/donedealcli/SKILL.md',
}


def positive(value):
    number = float(value)
    if not 0 < number < float('inf'):
        raise argparse.ArgumentTypeError('must be a positive finite number')
    return number


def count(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError('must be a positive integer')
    return number


def workers(value):
    number = int(value)
    if not 1 <= number <= 8:
        raise argparse.ArgumentTypeError('must be between 1 and 8')
    return number


def build_parser():
    parser = argparse.ArgumentParser(
        prog='donedealcli',
        description='Collect and search DoneDeal vehicle adverts locally. Made to be driven by Codex or Claude Code. '
                    'Output is JSON. Unofficial; not affiliated with DoneDeal.')
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    parser.add_argument('--db', default=DEFAULT_DB, help='SQLite database path (default: %(default)s; or set DONEDEALCLI_DB)')
    commands = parser.add_subparsers(dest='command', required=True, metavar='COMMAND')

    crawl = commands.add_parser('collect', help='Fetch result pages and full advert descriptions (bounded)')
    crawl.add_argument('urls', nargs='+', help='DoneDeal search result URLs, e.g. https://www.donedeal.ie/cars?make=BMW')
    crawl.add_argument('--max-pages', type=count, default=10, help='Result pages to visit (default: %(default)s)')
    crawl.add_argument('--max-listings', type=count, default=100, help='Adverts to fetch (default: %(default)s)')

    full = commands.add_parser('scan', help='Fetch every result page and advert for one search URL (resumable)')
    full.add_argument('url', help='One DoneDeal search result URL')
    full.add_argument('--checkpoint', help='Progress file; rerun with the same file to resume (default: derived from the URL)')
    full.add_argument('--workers', type=workers, default=2, help='Parallel advert fetches, 1-8 (default: %(default)s)')
    full.add_argument('--delay', type=positive, default=1.0, help='Seconds between requests per worker (default: %(default)s)')

    find = commands.add_parser('search', help='Search collected adverts (no network)')
    find.add_argument('--contains', help='Case-insensitive substring of title or description; "40i" also matches "340i", "M140i"')
    find.add_argument('--description-only', action='store_true', help='Match --contains against the description only')
    find.add_argument('--make', help='Make, e.g. BMW')
    find.add_argument('--category', choices=['cars', 'motorbikes'], help='Vehicle category')
    find.add_argument('--max-price', type=positive, help='Price in EUR strictly below this; adverts without a price are excluded')
    find.add_argument('--engine', help='Engine code mentioned in the advert, e.g. B58')
    find.add_argument('--allow-inferred', action='store_true', help='With --engine B58, also match likely model badges (labelled "inferred")')
    find.add_argument('--max-weight', type=positive, help='Advert-stated weight in kg strictly below this')
    find.add_argument('--drop-days', type=count, help='Only adverts whose price dropped within this many days')
    find.add_argument('--fresh-days', type=count, default=7, help='Ignore adverts not seen in this many days (default: %(default)s)')
    find.add_argument('--include-stale', action='store_true', help='Include adverts not seen recently')
    find.add_argument('--save', metavar='NAME', help='Save these criteria to rerun later with "run NAME"')

    history = commands.add_parser('history', help='Show every stored observation of one advert, with changes')
    history.add_argument('id', help='Advert ID (the number at the end of its URL)')
    verify = commands.add_parser('verify', help='Re-fetch advert URLs to check they are still live')
    verify.add_argument('urls', nargs='+', help='Advert URLs')
    commands.add_parser('status', help='Stored advert count and the latest collection report')
    commands.add_parser('saved', help='List saved searches')
    run = commands.add_parser('run', help='Rerun a saved search')
    run.add_argument('name')

    skill = commands.add_parser('install-skill', help='Install the agent skill for Claude Code and/or Codex')
    skill.add_argument('--agent', choices=['claude', 'codex', 'both'], default='both', help='Which agent (default: %(default)s)')
    return parser


def default_checkpoint(url):
    slug = ''.join(c if c.isalnum() else '-' for c in url.split('donedeal.ie', 1)[-1]).strip('-') or 'scan'
    return DATA_DIR / 'scans' / f'{slug[:80]}.json'


def install_skill(agent):
    chosen = ['claude', 'codex'] if agent == 'both' else [agent]
    installed = []
    for name in chosen:
        target = SKILL_TARGETS[name]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SKILL_SOURCE, target)
        installed.append({'agent': name, 'path': str(target)})
    return {'installed': installed, 'note': 'Restart Claude Code or Codex if the skill does not appear.'}


def main(argv=None):
    args = vars(build_parser().parse_args(argv))
    path, command = args.pop('db'), args.pop('command')
    try:
        if command == 'install-skill':
            print(json.dumps(install_skill(args['agent']), indent=2))
            raise SystemExit(0)
        if path != ':memory:':
            Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
            path = str(Path(path).expanduser())
        store = Store(path)
        code = 0
        if command == 'collect':
            result = collect(store, args['urls'], args['max_pages'], args['max_listings'])
            code = 2 if result['failures'] or result['pending_pages'] else 0
        elif command == 'scan':
            checkpoint = Path(args['checkpoint']).expanduser() if args['checkpoint'] else default_checkpoint(args['url'])
            checkpoint.parent.mkdir(parents=True, exist_ok=True)
            state = scan(store, args['url'], checkpoint, args['workers'], args['delay'])
            store.db.close()
            # scan() prints its own progress and final report as JSON lines.
            raise SystemExit(2 if state.get('discovery_error') or state.get('failures') or state['phase'] != 'finished' else 0)
        elif command == 'search':
            name = args.pop('save')
            if name:
                with store.db:
                    store.db.execute('INSERT INTO searches VALUES(?,?) ON CONFLICT(name) DO UPDATE SET criteria=excluded.criteria', (name, json.dumps(args)))
            result = search(store, args)
        elif command == 'history':
            result = {'id': args['id'], 'observations': store.history(args['id'])}
        elif command == 'verify':
            client = Client()
            result = {'verified': [], 'failures': []}
            for url in dict.fromkeys(args['urls']):
                try:
                    listing = parse_listing(client.get(url), url)
                    store.observe(listing)
                    result['verified'].append(listing)
                except (ValueError, OSError) as exc:
                    result['failures'].append({'url': url, 'error': str(exc)})
            code = 2 if result['failures'] else 0
        elif command == 'status':
            result = {'database': path, 'stored_listings': len(store.listings()), 'latest_run': store.latest_run()}
        elif command == 'saved':
            result = [{'name': r['name'], 'criteria': json.loads(r['criteria'])} for r in store.db.execute('SELECT * FROM searches ORDER BY name')]
        else:
            row = store.db.execute('SELECT criteria FROM searches WHERE name=?', (args['name'],)).fetchone()
            if not row:
                raise ValueError('Saved search not found')
            result = search(store, json.loads(row['criteria']))
        store.db.close()
        print(json.dumps(result, indent=2, ensure_ascii=False))
        raise SystemExit(code)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(json.dumps({'error': str(exc), 'complete': False}))
        raise SystemExit(2)
