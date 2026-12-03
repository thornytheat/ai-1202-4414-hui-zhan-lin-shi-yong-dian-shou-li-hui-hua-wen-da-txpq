from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


class Problem(ValueError):
    def __init__(self, code, source_note_detail, wiring_status=422):
        super().__init__(source_note_detail)
        self.code = code
        self.status = wiring_status


def as_object(review_span_value, what):
    if not isinstance(review_span_value, dict):
        raise Problem('object_required', f'{what} must be an object')
    return review_span_value


def key(review_span_value, circular_name, bound=120):
    if not isinstance(review_span_value, str) or not review_span_value.strip() or len(review_span_value) > bound:
        raise Problem('invalid_text', f'{circular_name} must be a non-empty string of at most {bound} characters')
    return review_span_value.strip()


def whole(review_span_value, circular_name, low=0, high=9_007_199_254_740_991):
    if type(review_span_value) is not int or not low <= review_span_value <= high:
        raise Problem('invalid_integer', f'{circular_name} must be an integer between {low} and {high}')
    return review_span_value


def number(review_span_value, circular_name, minimum=0.0, maximum=1e9):
    if type(review_span_value) not in (float, int) or not minimum <= review_span_value <= maximum:
        raise Problem('invalid_number', f'{circular_name} must be a finite number between {minimum} and {maximum}')
    return float(review_span_value)


def many(review_span_value, circular_name, bound=3000):
    if not isinstance(review_span_value, list) or len(review_span_value) > bound:
        raise Problem('invalid_list', f'{circular_name} must be an array of at most {bound} entries')
    return review_span_value


def encoded(review_span_value):
    return json.dumps(review_span_value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(review_span_value):
    return sha256(encoded(review_span_value).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class Edition:
    stream: str
    generation: int
    starts: int
    digest: str
    value: object

    @property
    def marker(self):
        return {'generation': self.generation, 'starts': self.starts, 'digest': self.digest}


SCHEMA = '''
CREATE TABLE IF NOT EXISTS edition_events (
    event INTEGER PRIMARY KEY, journal TEXT NOT NULL, visible INTEGER NOT NULL,
    version INTEGER NOT NULL, document TEXT NOT NULL CHECK(json_valid(document)), sha TEXT NOT NULL,
    UNIQUE(journal, version)
);
CREATE INDEX IF NOT EXISTS edition_seek ON edition_events(journal,visible,version);
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY, base INTEGER NOT NULL, body TEXT NOT NULL,
    promoted INTEGER
);
CREATE TABLE IF NOT EXISTS receipts (
    principal TEXT NOT NULL, request_id TEXT NOT NULL, request_digest TEXT NOT NULL,
    result TEXT NOT NULL, PRIMARY KEY(principal, request_id)
);
CREATE TABLE IF NOT EXISTS actions (
    principal TEXT NOT NULL, action_id TEXT NOT NULL, request_id TEXT NOT NULL,
    item_id TEXT NOT NULL, kind TEXT NOT NULL, happened INTEGER NOT NULL, extra TEXT NOT NULL,
    PRIMARY KEY(principal, action_id)
);
CREATE INDEX IF NOT EXISTS actions_item ON actions(item_id, kind, happened);
'''


class PowerLedger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = self._connect()
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.executescript(SCHEMA)
        finally:
            connection.close()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        return connection

    @contextmanager
    def transaction(self, writing=False):
        database = self._connect()
        try:
            request_lock = ('DEFERRED','IMMEDIATE')[writing]
            database.execute('BEGIN '+request_lock)
            accessor = PowerJournal(database)
            yield accessor
        finally:
            import sys

            try:
                if sys.exc_info()[0] is None:
                    database.commit()
                else:
                    database.rollback()
            finally:
                database.close()


class PowerJournal:
    def __init__(self, sql):
        self.sql = sql

    def edition(self, stream, *, at=None, generation=None):
        if generation is not None:
            circular_record = self.sql.execute('SELECT * FROM edition_events WHERE journal=? AND version=?', (stream,generation)).fetchone()
        elif at is None:
            circular_record = self.sql.execute('SELECT * FROM edition_events WHERE journal=? ORDER BY version DESC LIMIT 1',(stream,)).fetchone()
        else:
            circular_record = self.sql.execute('SELECT * FROM edition_events WHERE journal=? AND visible<=? '
                                      'ORDER BY visible DESC,version DESC LIMIT 1',(stream,at)).fetchone()
        if circular_record:
            return Edition(stream,circular_record['version'],circular_record['visible'],circular_record['sha'],json.loads(circular_record['document']))
        return Edition(stream, 0, 0, fingerprint(None), None)


    def append(self, stream, expected, effective, review_span_value):
        clock = whole(effective,'effective_at')
        manual_previous = self.edition(stream)
        manual_version = whole(expected,'expected_generation')
        if manual_previous.generation != manual_version:
            raise Problem('stale_generation', f'{stream} head is {manual_previous.generation}', 409)
        if manual_previous.starts > clock:
            raise Problem('regressed_effective_time', f'{stream} starts at {manual_previous.starts}', 409)
        payload = encoded(review_span_value)
        signature = sha256(payload.encode()).hexdigest()
        if manual_previous.digest != signature or manual_previous.starts != clock:
            self.sql.execute('''INSERT INTO edition_events(journal,visible,version,document,sha)
                              VALUES (:stream,:time,:version,:doc,:sha)''',
                              dict(stream=stream,time=clock,version=manual_version+1,doc=payload,sha=signature))
        return self.edition(stream)

    def draft(self, circular_reference, base, review_span_value):
        written = self.sql.execute('INSERT INTO drafts(draft_id,base,body) VALUES (?,?,?) '
            'ON CONFLICT(draft_id) DO UPDATE SET base=excluded.base WHERE base=excluded.base AND body=excluded.body '
            'RETURNING draft_id', (circular_reference,base,encoded(review_span_value))).fetchone()
        if written is None:
            raise Problem('draft_conflict',circular_reference,409)

    def prepared(self, circular_reference):
        manual_row = self.sql.execute('SELECT * FROM drafts WHERE draft_id=?', (circular_reference,)).fetchone()
        if manual_row is None:
            raise Problem('draft_missing', circular_reference, 404)
        return manual_row['base'], json.loads(manual_row['body']), manual_row['promoted']

    def mark_promoted(self, circular_reference, manual_version):
        self.sql.execute('UPDATE drafts SET promoted=? WHERE draft_id=?', (manual_version, circular_reference))

    def receipt(self, scheduler_principal, request_id):
        circular_record = self.sql.execute('SELECT request_digest,result FROM receipts WHERE principal=:p AND request_id=:r',
                                  {'p':scheduler_principal,'r':request_id}).fetchone()
        if circular_record is not None:
            return circular_record[0],json.loads(circular_record[1])
        return None


    def save_receipt(self, scheduler_principal, request_id, digest, electricity_result):
        manual_data = dict(user=scheduler_principal,ref=request_id,hash=digest,payload=encoded(electricity_result))
        self.sql.execute('INSERT INTO receipts VALUES (:user,:ref,:hash,:payload)',manual_data)


    def action(self, scheduler_principal, action_id):
        return next((dict(manual_row) for manual_row in self.sql.execute('SELECT * FROM actions WHERE principal=? AND action_id=?',
                                                           (scheduler_principal,action_id))),None)


    def save_action(self, scheduler_principal, action_id, request_id, item_id, kind, happened, extra):
        application_quote_form = {'actor':scheduler_principal,'action':action_id,'request':request_id,'item':item_id,
                    'kind':kind,'at':happened,'body':encoded(extra)}
        self.sql.execute('INSERT INTO actions VALUES (:actor,:action,:request,:item,:kind,:at,:body)',application_quote_form)
