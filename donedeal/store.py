import json
import sqlite3
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS listings(id TEXT PRIMARY KEY, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS observations(seq INTEGER PRIMARY KEY, id TEXT NOT NULL, seen_at TEXT NOT NULL, data TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS observations_id ON observations(id,seen_at);
        CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT, report TEXT);
        CREATE TABLE IF NOT EXISTS searches(name TEXT PRIMARY KEY, criteria TEXT NOT NULL);
        ''')

    def observe(self, listing, timestamp=None):
        timestamp = timestamp or now()
        data = json.dumps(listing, sort_keys=True)
        with self.db:
            self.db.execute('INSERT INTO listings VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen,data=excluded.data', (listing['id'], timestamp, timestamp, data))
            self.db.execute('INSERT INTO observations(id,seen_at,data) VALUES(?,?,?)', (listing['id'], timestamp, data))

    def listings(self):
        return [dict(json.loads(row['data']), first_seen=row['first_seen'], last_seen=row['last_seen']) for row in self.db.execute('SELECT * FROM listings ORDER BY id')]

    def history(self, identity):
        rows = self.db.execute('SELECT seen_at,data FROM observations WHERE id=? ORDER BY seen_at,seq', (identity,))
        result, previous = [], None
        for row in rows:
            data = json.loads(row['data'])
            changes = {} if previous is None else {k: {'before': previous.get(k), 'after': v} for k, v in data.items() if previous.get(k) != v}
            result.append({'seen_at': row['seen_at'], 'listing': data, 'changes': changes})
            previous = data
        return result

    def report(self, started, report):
        with self.db:
            self.db.execute('INSERT INTO runs(started_at,finished_at,report) VALUES(?,?,?)', (started, now(), json.dumps(report)))

    def latest_run(self):
        row = self.db.execute('SELECT * FROM runs ORDER BY id DESC LIMIT 1').fetchone()
        return dict(row, report=json.loads(row['report'])) if row else None
