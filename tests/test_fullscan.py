import json
import tempfile
import unittest
from pathlib import Path
from donedeal.fullscan import scan
from donedeal.store import Store
from test_research import FakeClient, ROOT, URL, html


def result_page(links, current, total, next_offset, count):
    data = {'props': {'pageProps': {'ads': [{'friendlyUrl': u} for u in links], 'paging': {'currentPage': current, 'totalPages': total, 'nextFrom': next_offset, 'totalResults': count}}}}
    return '<script id="__NEXT_DATA__">' + json.dumps(data) + '</script>'


class FullScanTests(unittest.TestCase):
    def test_all_pages_and_resume(self):
        second = URL.replace('/123', '/124')
        client = FakeClient({ROOT: result_page([URL], 1, 2, 1, 2), ROOT + '?start=1': result_page([second], 2, 2, 2, 2), URL: html(), second: html().replace('/123', '/124')})
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(':memory:')
            path = Path(tmp) / 'scan.json'
            state = scan(store, ROOT, path, workers=1, delay=0, client_factory=lambda: client)
            self.assertEqual(len(state['done']), 2)
            self.assertTrue(state['report']['all_result_pages_traversed'])
            self.assertEqual(state['report']['pending_adverts'], 0)
            calls = len(client.calls)
            scan(store, ROOT, path, workers=1, delay=0, client_factory=lambda: client)
            self.assertEqual(len(client.calls), calls)

    def test_block_stops_dispatch(self):
        from donedeal.source import SourceError
        second = URL.replace('/123', '/124')
        client = FakeClient({ROOT: result_page([URL, second], 1, 1, 0, 2), URL: SourceError('HTTP Error 429')})
        with tempfile.TemporaryDirectory() as tmp:
            state = scan(Store(':memory:'), ROOT, Path(tmp) / 'scan.json', workers=1, delay=0, client_factory=lambda: client)
            self.assertEqual(state['phase'], 'blocked')
            self.assertNotIn(second, client.calls)
            self.assertEqual(state['report']['pending_adverts'], 2)
