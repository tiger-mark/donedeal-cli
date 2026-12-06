import json
import unittest
from datetime import datetime, timedelta, timezone
from donedeal.source import SourceError, Page, parse_listing, valid_url
from donedeal.store import Store
from donedeal.research import collect, search

ROOT = 'https://www.donedeal.ie/cars'
URL = 'https://www.donedeal.ie/cars-for-sale/bmw/123'


def html(title='BMW M140i', price=25000, description='B58 engine, clean car', currency='EUR'):
    return '<script type="application/ld+json">' + json.dumps({'@type': 'Car', 'name': title, 'description': description, 'brand': {'name': 'BMW'}, 'offers': {'price': price, 'priceCurrency': currency}, 'url': URL}) + '</script>'


class FakeClient:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def get(self, url):
        self.calls.append(url)
        value = self.pages[url]
        if isinstance(value, Exception):
            raise value
        return value


class Tests(unittest.TestCase):
    def setUp(self):
        self.store = Store(':memory:')

    def tearDown(self):
        self.store.db.close()

    def add(self, **kw):
        listing = parse_listing(html(**kw), URL)
        self.store.observe(listing)
        return listing

    def test_embedded_full_description_and_pagination(self):
        data = {'props': {'pageProps': {'id': 123, 'state': 'Published', 'header': 'BMW 340i', 'description': 'Full text with 40i at the end', 'price': '25,000', 'currency': 'EUR', 'section': {'name': 'cars'}, 'displayAttributes': [{'name': 'make', 'value': 'BMW'}]}}}
        markup = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(data) + '</script>'
        listing = parse_listing(markup + html(description='Truncated...'), URL)
        self.assertEqual(listing['description'], 'Full text with 40i at the end')
        self.assertEqual(listing['price'], 25000)
        data['props']['pageProps'] = {'ads': [{'friendlyUrl': URL}], 'paging': {'currentPage': 1, 'totalPages': 3, 'nextFrom': 30}}
        page = Page('<script id="__NEXT_DATA__">' + json.dumps(data) + '</script>', ROOT + '?make=BMW')
        self.assertEqual(page.next, [ROOT + '?make=BMW&start=30'])
        self.assertEqual(page.links, [URL])

    def test_truncated_description_rejected(self):
        with self.assertRaises(SourceError):
            parse_listing(html(description='Shortened...'), URL)

    def test_commercial_and_classic_urls(self):
        from donedeal.source import advert_id
        for category in ['commercials', 'vintagecars']:
            url = URL.replace('cars-for-sale', category + '-for-sale')
            body = html().replace('cars-for-sale', category + '-for-sale')
            self.assertEqual(advert_id(url), '123')
            self.assertEqual(parse_listing(body, url)['category'], category)

    def test_partial_words(self):
        for model in ['340i', '440i', 'M140i', 'M240i']:
            self.add(title='BMW ' + model, description='For sale: ' + model)
            self.assertEqual(search(self.store, {'contains': '40I', 'description_only': True})['count'], 1)

    def test_description_only(self):
        self.add()
        self.assertEqual(search(self.store, {'contains': '40i', 'description_only': True})['count'], 0)

    def test_price_boundary_currency_and_missing(self):
        for price, currency in [(30000, 'EUR'), (20000, 'GBP'), (None, 'EUR')]:
            self.add(price=price, currency=currency)
            self.assertEqual(search(self.store, {'max_price': 30000})['count'], 0)
        self.add(price=29999)
        self.assertEqual(search(self.store, {'max_price': 30000})['count'], 1)

    def test_history_and_drops(self):
        a = parse_listing(html(price=29000), URL)
        b = parse_listing(html(price=27000, description='Updated advert'), URL)
        first = (datetime.now(timezone.utc) - timedelta(days=20)).isoformat()
        self.store.observe(a, first)
        self.store.observe(b)
        self.assertEqual(self.store.listings()[0]['first_seen'], first)
        self.assertEqual(self.store.history('123')[1]['changes']['price']['before'], 29000)
        self.assertEqual(search(self.store, {'drop_days': 30})['count'], 1)
        self.assertEqual(search(self.store, {'drop_days': 1})['count'], 0)

    def test_inference_is_opt_in(self):
        self.add(description='Clean car')
        self.assertEqual(search(self.store, {'engine': 'B58'})['count'], 0)
        result = search(self.store, {'engine': 'B58', 'allow_inferred': True})
        self.assertEqual(result['results'][0]['match_evidence'][0]['status'], 'inferred')

    def test_weight_ambiguity_and_luggage(self):
        for description in ['Luggage capacity 120 kg', 'dry weight 150 kg, wet weight 170 kg', 'weight 160 kg']:
            self.add(description=description)
            self.assertEqual(search(self.store, {'max_weight': 160})['count'], 0)
        self.add(description='Dry weight 150 kg')
        self.assertEqual(search(self.store, {'max_weight': 160})['count'], 1)

    def test_stale(self):
        listing = parse_listing(html(), URL)
        self.store.observe(listing, (datetime.now(timezone.utc) - timedelta(days=8)).isoformat())
        self.assertEqual(search(self.store, {})['count'], 0)
        self.assertEqual(search(self.store, {'include_stale': True})['count'], 1)

    def test_pagination_dedup(self):
        second = ROOT + '?page=2'
        client = FakeClient({ROOT: f'<a href="{URL}">ad</a><a rel="next" href="{second}">next</a>', second: f'<a href="{URL}">ad</a>', URL: html()})
        result = collect(self.store, [ROOT], client=client)
        self.assertEqual(result['pages_visited'], 2)
        self.assertEqual(result['adverts_stored'], 1)
        self.assertEqual(client.calls.count(URL), 1)
        self.assertFalse(result['complete'])

    def test_pagination_cycle_and_limit(self):
        client = FakeClient({ROOT: f'<a href="{URL}">ad</a><a rel="next" href="{ROOT}">next</a>', URL: html()})
        self.assertTrue(collect(self.store, [ROOT], client=client)['failures'])
        client.pages[ROOT] = f'<a href="{URL}">ad</a><a rel="next" href="{ROOT}?page=2">next</a>'
        self.assertTrue(collect(self.store, [ROOT], max_pages=1, client=client)['pending_pages'])

    def test_blocked_and_unknown_never_complete(self):
        for page in [SourceError('HTTP 403'), '<html>unsupported</html>']:
            result = collect(self.store, [ROOT], client=FakeClient({ROOT: page}))
            self.assertTrue(result['failures'])
            self.assertEqual(result['adverts_stored'], 0)
            self.assertFalse(result['complete'])

    def test_parser_fails_closed(self):
        for body in ['<html>Security Check</html>', html() + html()]:
            with self.assertRaises(SourceError):
                parse_listing(body, URL)
        with self.assertRaises(SourceError):
            parse_listing(html(price='POA'), URL)
        with self.assertRaises(SourceError):
            valid_url('https://evil.example/cars')

    def test_price_and_description_exact(self):
        listing = parse_listing(html(description='Full 340i description & history', price=12345), URL)
        self.assertEqual(listing['description'], 'Full 340i description & history')
        self.assertEqual(listing['price'], 12345)
        self.assertEqual(listing['url'], URL)


if __name__ == '__main__':
    unittest.main()


class CliTests(unittest.TestCase):
    def test_install_skill_copies_to_both_agents(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from donedeal import cli
        with tempfile.TemporaryDirectory() as home:
            targets = {'claude': Path(home) / 'c/SKILL.md', 'codex': Path(home) / 'x/SKILL.md'}
            with mock.patch.dict(cli.SKILL_TARGETS, targets):
                result = cli.install_skill('both')
            self.assertEqual({r['agent'] for r in result['installed']}, {'claude', 'codex'})
            for path in targets.values():
                self.assertTrue(path.read_text().startswith('---\nname: donedealcli\n'))

    def test_default_checkpoint_is_per_scope(self):
        from donedeal.cli import default_checkpoint
        a = default_checkpoint('https://www.donedeal.ie/cars?make=BMW')
        b = default_checkpoint('https://www.donedeal.ie/motorbikes?make=Honda')
        self.assertNotEqual(a, b)
        self.assertEqual(a.name, 'cars-make-BMW.json')

    def test_scan_defaults_are_gentle(self):
        import inspect
        from donedeal.fullscan import scan
        params = inspect.signature(scan).parameters
        self.assertEqual(params['workers'].default, 2)
        self.assertEqual(params['delay'].default, 1.0)


class B58InferenceTests(unittest.TestCase):
    def test_badge_must_be_in_title_and_era(self):
        from donedeal.research import b58_candidate
        self.assertTrue(b58_candidate('BMW M140i Shadow Edition 2018'))
        self.assertTrue(b58_candidate('BMW 340i M Sport'))
        self.assertFalse(b58_candidate('BMW E38 740i 1998'))
        self.assertFalse(b58_candidate('BMW 640i Convertible 2011'))
        self.assertFalse(b58_candidate('RARE BMW 125d, M sport'))
        self.assertFalse(b58_candidate('BMW E38 740i'))
        self.assertFalse(b58_candidate('BMW 740i ALPINA E65 N62T 4.0'))
        self.assertFalse(b58_candidate('BMW 340i N55 2015'))
