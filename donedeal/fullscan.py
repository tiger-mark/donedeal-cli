"""Resumable, uncapped discovery followed by bounded concurrent advert fetches."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from .source import Client, Page, SourceError, advert_id, parse_listing, valid_url
from .store import Store, now


def checkpoint(path, state):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(state, ensure_ascii=False))
    temporary.replace(path)


def scan(store, root, path, workers=2, delay=1.0, client_factory=None):
    root = valid_url(root)
    factory = client_factory or (lambda: Client(delay=delay))
    if path.exists():
        state = json.loads(path.read_text())
        if state['root'] != root:
            raise ValueError('Checkpoint belongs to another search scope')
    else:
        state = {'root': root, 'started_at': now(), 'next': root, 'pages': [], 'adverts': {}, 'done': [], 'failures': {}, 'phase': 'discovery'}
    client = factory()
    visited = {p['url'] for p in state['pages']}
    try:
        while state['next']:
            url = state['next']
            if url in visited:
                raise SourceError('Pagination cycle detected')
            page = Page(client.get(url), url)
            if not page.paging:
                raise SourceError('Full scan requires explicit embedded pagination')
            paging = page.paging
            expected_page = len(state['pages']) + 1
            if paging['currentPage'] != expected_page:
                raise SourceError(f'Expected page {expected_page}, received {paging["currentPage"]}')
            if not page.links and paging['totalResults'] != 0:
                raise SourceError('Nonempty reported inventory has no advert links')
            ids = [advert_id(link) for link in page.links]
            if ids and any(p['ids'] == ids for p in state['pages']):
                raise SourceError('Repeated page contents; cannot establish traversal')
            for link in page.links:
                state['adverts'][advert_id(link)] = link
            state['pages'].append({'url': url, 'ids': ids, **paging})
            visited.add(url)
            state['next'] = page.next[0] if page.next else None
            checkpoint(path, state)
            if len(state['pages']) % 10 == 0 or not state['next']:
                print(json.dumps({'phase': 'discovery', 'pages': len(state['pages']), 'reported_pages': paging['totalPages'], 'unique_adverts': len(state['adverts'])}), flush=True)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        state['discovery_error'] = str(exc)
        checkpoint(path, state)
        print(json.dumps({'phase': 'discovery_failed', 'error': str(exc)}), flush=True)
        return state
    state.pop('discovery_error', None)
    state['phase'] = 'adverts'
    done = set(state['done'])
    pending = [(identity, url) for identity, url in state['adverts'].items() if identity not in done]

    def fetch(item):
        identity, url = item
        try:
            return identity, parse_listing(factory().get(url), url), None
        except (ValueError, OSError, KeyError, TypeError) as exc:
            return identity, None, str(exc)

    # Batches bound in-flight work and let a security/rate-limit response halt dispatch.
    blocked = False
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(pending), workers):
            began = time.monotonic()
            for identity, listing, error in pool.map(fetch, pending[start:start + workers]):
                if error:
                    state['failures'][identity] = error
                    if any(s in error for s in ['HTTP Error 403', 'HTTP Error 429', 'security check']):
                        blocked = True
                else:
                    store.observe(listing)
                    done.add(identity)
                    state['failures'].pop(identity, None)
            state['done'] = sorted(done)
            checkpoint(path, state)
            if start % (workers * 10) == 0 or start + workers >= len(pending) or blocked:
                print(json.dumps({'phase': 'adverts', 'stored': len(done), 'discovered': len(state['adverts']), 'failures': len(state['failures']), 'blocked': blocked}), flush=True)
            if blocked:
                break
            time.sleep(max(0, delay - (time.monotonic() - began)))
    state['phase'] = 'blocked' if blocked else 'finished'
    state['finished_at'] = now()
    checkpoint(path, state)
    report = {'scope': [root], 'complete': False, 'all_result_pages_traversed': state['next'] is None,
              'pages_visited': len(state['pages']), 'reported_total_first': state['pages'][0]['totalResults'],
              'reported_total_last': state['pages'][-1]['totalResults'], 'unique_adverts_discovered': len(state['adverts']),
              'adverts_stored': len(done), 'pending_adverts': len(state['adverts']) - len(done), 'failures': state['failures'],
              'coverage_note': 'All available pages requested without a page/listing cap. Unique IDs and full descriptions retained. Inventory changes during traversal can cause gaps; reported totals and unique ID counts must be compared.'}
    state['report'] = report
    checkpoint(path, state)
    store.report(state['started_at'], report)
    print(json.dumps(report), flush=True)
    return state

