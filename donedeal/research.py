import re
from datetime import datetime, timedelta, timezone
from .source import Client, Page, SourceError, parse_listing, valid_url, advert_id
from .store import now


def collect(store, seeds, max_pages=10, max_listings=100, client=None):
    client = client or Client()
    started = now()
    queue = list(dict.fromkeys(valid_url(s) for s in seeds))
    visited, seen, failures, terminal = set(), set(), [], []
    fetched = 0
    pagination = []
    fingerprints = set()
    while queue and len(visited) < max_pages:
        url = queue.pop(0)
        if url in visited:
            failures.append({'url': url, 'error': 'Pagination cycle or overlap; coverage uncertain'})
            continue
        visited.add(url)
        try:
            page = Page(client.get(url), url)
            if page.paging:
                pagination.append({'url': url, **page.paging})
            fingerprint = tuple(sorted(advert_id(link) for link in page.links))
            if fingerprint and fingerprint in fingerprints:
                raise SourceError('Repeated result page: pagination may be ignored')
            fingerprints.add(fingerprint)
            if not page.links:
                raise SourceError('No recognised advert links; cannot distinguish empty results from unsupported layout')
            for link in dict.fromkeys(page.links):
                identity = advert_id(link)
                if identity in seen:
                    continue
                if len(seen) >= max_listings:
                    failures.append({'url': url, 'error': 'Listing limit reached'})
                    break
                seen.add(identity)
                try:
                    listing = parse_listing(client.get(link), link)
                    store.observe(listing)
                    fetched += 1
                except (ValueError, OSError) as exc:
                    failures.append({'url': link, 'error': str(exc)})
            if not page.next:
                terminal.append(url)
            for link in dict.fromkeys(page.next):
                if link in visited:
                    failures.append({'url': link, 'error': 'Pagination cycle detected'})
                elif link not in queue:
                    queue.append(link)
        except (ValueError, OSError) as exc:
            failures.append({'url': url, 'error': str(exc)})
    report = {'scope': list(seeds), 'complete': False,
              'coverage_note': 'Bounded observations of the supplied scopes, not a marketplace snapshot. Embedded pagination is used when available; rel=next is a fallback. Listings may move between pages during collection.',
              'pagination': pagination, 'pages_visited': len(visited), 'unique_adverts_attempted': len(seen), 'adverts_stored': fetched,
              'pending_pages': queue, 'pages_without_next_link': terminal, 'failures': failures}
    store.report(started, report)
    return report


B58_BADGES = re.compile(r'\b(?:m140i|m240i|340i|440i|540i|640i|740i|840i)\b')
B58_FIRST_YEAR = 2015


def b58_candidate(title):
    """Badge in the title (not merely mentioned in the description), no stated
    year before the B58 existed, and no older chassis or other engine code."""
    title = title.casefold()
    if not B58_BADGES.search(title):
        return False
    # E-series chassis codes and other engine codes (N55, N62, S55…) predate or exclude the B58.
    if re.search(r'\be\d{2}\b|\b[ns]\d{2}', title):
        return False
    years = [int(y) for y in re.findall(r'\b(19[89]\d|20[0-4]\d)\b', title)]
    return not years or min(years) >= B58_FIRST_YEAR


def search(store, criteria):
    results = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=criteria.get('fresh_days', 7))
    for listing in store.listings():
        if not criteria.get('include_stale') and datetime.fromisoformat(listing['last_seen']) < cutoff:
            continue
        if criteria.get('category') and listing['category'] != criteria['category']:
            continue
        text = (listing['title'] + '\n' + listing['description']).casefold()
        make = criteria.get('make')
        if make and make.casefold() != listing['make'].casefold() and not re.search(r'\b' + re.escape(make.casefold()) + r'\b', listing['title'].casefold()):
            continue
        field = listing['description'].casefold() if criteria.get('description_only') else text
        if criteria.get('contains') and criteria['contains'].casefold() not in field:
            continue
        if criteria.get('max_price') is not None and (listing['currency'] != 'EUR' or listing['price'] is None or listing['price'] >= criteria['max_price']):
            continue
        evidence = []
        if criteria.get('engine'):
            engine = criteria['engine'].casefold()
            if re.search(r'\b' + re.escape(engine) + r'\b', text):
                evidence.append({'field': 'engine', 'value': engine.upper(), 'status': 'advert_claim', 'reason': 'Engine code appears in advert; fitment not independently verified'})
            elif engine == 'b58' and criteria.get('allow_inferred') and b58_candidate(listing['title']):
                evidence.append({'field': 'engine', 'value': 'B58', 'status': 'inferred', 'reason': 'Title has a B58-era model badge; generation, originality and VIN must be checked'})
            else:
                continue
        if criteria.get('max_weight') is not None:
            matches = re.findall(r'\b(\d{2,3}(?:\.\d+)?)\s*kg\b', text)
            # Require weight context so luggage capacity is not interpreted as vehicle mass.
            weights = re.findall(r'(?:dry|wet|kerb|curb|weight|weighs)[^\n.]{0,20}?\b(\d{2,3}(?:\.\d+)?)\s*kg\b', text)
            if len(set(weights)) != 1 or len(set(matches)) != 1 or float(weights[0]) >= criteria['max_weight']:
                continue
            evidence.append({'field': 'weight_kg', 'value': float(weights[0]), 'status': 'advert_claim', 'reason': 'Weight stated in advert; dry and wet definitions are not interchangeable'})
        if criteria.get('drop_days'):
            since = datetime.now(timezone.utc) - timedelta(days=criteria['drop_days'])
            history = store.history(listing['id'])
            drops = []
            for before, after in zip(history, history[1:]):
                a, b = before['listing'], after['listing']
                if datetime.fromisoformat(before['seen_at']) >= since and a['currency'] == b['currency'] == 'EUR' and a['price'] is not None and b['price'] is not None and b['price'] < a['price']:
                    drops.append({'before': a['price'], 'after': b['price'], 'observed_at': after['seen_at']})
            if not drops:
                continue
            evidence.append({'field': 'price_drops', 'status': 'observed', 'value': drops})
        results.append(dict(listing, match_evidence=evidence))
    return {'criteria': criteria, 'count': len(results), 'results': results, 'coverage': store.latest_run(),
            'warnings': ['Matches cover stored observations only, not the entire marketplace.', 'Last seen is an observation timestamp, not proof the advert is still available.', 'Missing specifications are excluded; ask your agent to research model specifications and cite sources.', 'Price drops require two observations within the requested window; historical prices are not backfilled.']}
