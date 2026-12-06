"""Conservative public HTML adapter; never treats an unknown layout as empty."""
import json
import math
import re
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode
from urllib.request import Request, urlopen


USER_AGENT = 'donedealcli/0.1 (+https://github.com/tiger-mark/donedeal-cli)'


class SourceError(ValueError):
    pass


def valid_url(url):
    p = urlsplit(url)
    if p.scheme != 'https' or p.hostname not in {'www.donedeal.ie', 'donedeal.ie'} or p.username or p.password or p.port not in (None, 443):
        raise SourceError('Only HTTPS DoneDeal URLs are allowed')
    return urlunsplit(('https', 'www.donedeal.ie', p.path, p.query, ''))


def advert_id(url):
    url = valid_url(url)
    match = re.search(r'/(?:cars|motorbikes|commercials|vintagecars)-for-sale/[^/]+/(\d+)/?$', urlsplit(url).path)
    if not match:
        raise SourceError('Not a recognised supported vehicle advert URL')
    return match[1]


class Page(HTMLParser):
    def __init__(self, html, url):
        super().__init__(convert_charrefs=True)
        self.url, self.links, self.next, self.blocks = url, [], [], []
        self.capture, self.buffer = False, []
        self.next_data = None
        self.script_kind = None
        self.feed(html)
        self.paging = None
        if self.next_data:
            props = self.next_data.get('props', {}).get('pageProps', {})
            if 'ads' in props and 'paging' in props:
                self.paging = props['paging']
                self.links = [valid_url(a['friendlyUrl']) for a in props['ads']]
                self.next = []
                if self.paging['currentPage'] < self.paging['totalPages']:
                    parts = urlsplit(url)
                    query = dict(parse_qsl(parts.query))
                    query['start'] = str(self.paging['nextFrom'])
                    self.next = [urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ''))]

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'script' and (attrs.get('type') == 'application/ld+json' or attrs.get('id') == '__NEXT_DATA__'):
            self.capture, self.buffer = True, []
            self.script_kind = 'next' if attrs.get('id') == '__NEXT_DATA__' else 'ld'
        if tag in {'a', 'link'} and attrs.get('href'):
            link = urljoin(self.url, attrs['href'])
            try:
                link = valid_url(link)
            except ValueError:
                return
            if 'next' in attrs.get('rel', '').lower().split():
                self.next.append(link)
            try:
                advert_id(link)
                self.links.append(link.split('?')[0])
            except ValueError:
                pass

    def handle_data(self, data):
        if self.capture:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag == 'script' and self.capture:
            self.capture = False
            try:
                value = json.loads(''.join(self.buffer))
                if self.script_kind == 'next':
                    self.next_data = value
                else:
                    self.blocks.append(value)
            except ValueError:
                pass


def objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def parse_listing(html, url):
    identity = advert_id(url)
    page = Page(html, url)
    props = (page.next_data or {}).get('props', {}).get('pageProps', {})
    if str(props.get('id')) == identity and props.get('description') and props.get('header'):
        if props.get('state') != 'Published' or props.get('displayExpiredForSeo'):
            raise SourceError('Advert is not published')
        attrs = {a['name']: a.get('value') for a in props.get('displayAttributes', [])}
        raw_price = props.get('price')
        try:
            price = None if props.get('priceOnRequest') or raw_price is None else float(str(raw_price).replace(',', ''))
            if price is not None and (price < 0 or not math.isfinite(price)):
                raise ValueError()
        except (ValueError, TypeError):
            raise SourceError('Unrecognised asking price')
        return {'id': identity, 'url': valid_url(url).split('?')[0], 'title': props['header'],
                'description': props['description'], 'price': price, 'currency': props.get('currency'),
                'make': attrs.get('make', ''), 'category': props.get('section', {}).get('name'),
                'attributes': attrs, 'location': props.get('county'),
                'evidence': {'source': 'advert_next_data', 'description_complete': True,
                             'specifications': 'advert claims, not independently confirmed'}}
    candidates = []
    for block in page.blocks:
        for obj in objects(block):
            kind = obj.get('@type', [])
            kind = [kind] if isinstance(kind, str) else kind
            if any(k in kind for k in ['Vehicle', 'Car', 'Motorcycle', 'Product']) and obj.get('name') and obj.get('description'):
                candidates.append(obj)
    if len(candidates) != 1:
        raise SourceError('Expected one unambiguous structured advert with full description; adapter needs verification')
    obj = candidates[0]
    if str(obj['description']).rstrip().endswith(('...', '…')):
        raise SourceError('Truncated SEO description; full advert data required')
    if obj.get('url') and advert_id(urljoin(url, obj['url'])) != identity:
        raise SourceError('Structured advert identity differs from requested advert')
    offers = obj.get('offers', {})
    if isinstance(offers, list):
        if len(offers) != 1:
            raise SourceError('Ambiguous advert prices')
        offers = offers[0]
    price = offers.get('price')
    try:
        price = float(price) if price is not None else None
        if price is not None and (price < 0 or not math.isfinite(price)):
            raise ValueError()
    except (ValueError, TypeError):
        raise SourceError('Unrecognised asking price')
    brand = obj.get('brand', '')
    if isinstance(brand, dict):
        brand = brand.get('name', '')
    return {'id': identity, 'url': valid_url(url).split('?')[0], 'title': str(obj['name']),
            'description': str(obj['description']), 'price': price,
            'currency': offers.get('priceCurrency'), 'make': str(brand),
            'category': urlsplit(url).path.split('/')[1].removesuffix('-for-sale'),
            'evidence': {'source': 'advert_jsonld', 'specifications': 'seller claims, not independently confirmed'}}


class Client:
    def __init__(self, delay=1.0):
        self.delay, self.last = delay, 0

    def get(self, url):
        url = valid_url(url)
        time.sleep(max(0, self.delay - (time.monotonic() - self.last)))
        self.last = time.monotonic()
        try:
            with urlopen(Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'text/html'}), timeout=25) as response:
                valid_url(response.url)
                data = response.read(8_000_001)
                if len(data) > 8_000_000:
                    raise SourceError('Page exceeded size limit')
                html = data.decode('utf-8')
        except Exception as exc:
            raise SourceError(f'Fetch failed for {url}: {exc}') from exc
        if re.search(r'<title>[^<]*(?:Security Check|Access Denied|Just a moment)', html, re.I):
            raise SourceError('DoneDeal security check blocked collection')
        return html
