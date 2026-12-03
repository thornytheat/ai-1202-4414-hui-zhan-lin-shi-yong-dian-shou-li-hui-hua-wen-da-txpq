from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from urllib.parse import parse_qs, urlsplit

from .storage import Problem, encoded


ROOT_ROUTE = '/api/power'
MAX_BODY = 1_000_000
LOG = logging.getLogger(__name__)


class Service(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, desk, operator=None, readers=None):
        self.desk = desk
        self.operator = operator
        self.readers = readers or {}
        super().__init__(address, JSONHandler)

    def principal(self, authorization, operator=False):
        if authorization is None:
            if operator:
                raise Problem('unauthenticated','operator credential required',401)
            return 'reader'
        words = authorization.split(' ',1)
        if len(words) != 2 or words[0].lower() != 'bearer' or not words[1] or not words[1].isascii():
            raise Problem('unauthenticated','use bearer authorization',401)
        candidate = words[1].encode('ascii')
        authorized = [('operator',self.operator)] if operator else list(self.readers.items())
        matches = [name for name, secret in authorized if secret and compare_digest(secret.encode(),candidate)]
        if not matches:
            family = 'operator_required' if operator else 'unauthenticated'
            raise Problem(family,'key does not grant this operation',403 if operator else 401)
        return matches[0]

    def routes(self):
        base = ['GET /healthz', 'GET /routes', f'POST {ROOT_ROUTE}', f'GET {ROOT_ROUTE}/receipt?request_id=…',
                f'POST {ROOT_ROUTE}/feedback', f'POST {ROOT_ROUTE}/confirmation', 'GET /api/admin/editions']
        return base + [f'POST /api/admin/{name}' for name in self.desk.commands]


class JSONHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def log_message(self, format, *args):
        if len(args) >= 2:
            LOG.info('HTTP %s %s', self.command, args[1])

    def send_json(self, status, response):
        blob = encoded(response).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(blob)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(blob)

    def payload(self):
        supplied = self.headers.get('Content-Type')
        if supplied is None or self.headers.get_content_type() != 'application/json':
            raise Problem('invalid_content_type','request needs JSON',415)
        raw = self.headers.get('Content-Length','')
        if not raw.isdigit() or not raw.isascii() or len(raw)>12:
            raise Problem('length_required','missing decimal content size',411)
        count = int(raw)
        if count < 1 or count > MAX_BODY:
            raise Problem('oversize_body','content length outside accepted range',413)
        fault = Problem('invalid_json','invalid UTF-8 JSON',400)
        try:
            buffer = self.rfile.read(count)
            if len(buffer) != count:
                raise fault
            return json.loads(buffer.decode(),parse_constant=reject_number)
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
            raise fault from error

    def dispatch(self):
        desk = self.server.desk
        headers = self.headers
        path = urlsplit(self.path)
        authorization = headers.get('Authorization')

        def reader():
            return self.server.principal(authorization)

        def lookup():
            ids = parse_qs(path.query,keep_blank_values=True,max_num_fields=8).get('request_id',[])
            if len(ids) != 1:
                raise Problem('invalid_request_id','expected exactly one receipt id',400)
            return desk.receipt(reader(),ids[0])

        def administer():
            self.server.principal(authorization,operator=True)
            operation = path.path.rsplit('/',1)[-1]
            if self.command == 'GET' and operation == 'editions':
                return desk.editions()
            if self.command == 'POST' and operation in desk.commands:
                return desk.manage(operation,self.payload())
            raise Problem('route_missing','unknown edition operation',404)

        handlers = {('GET', '/healthz'): lambda: dict(service='exhibitpower',status='ok',engine='sqlite-wal'),
                    ('GET', '/routes'): lambda: {'routes': self.server.routes()},
                    ('POST', ROOT_ROUTE): lambda: desk.search(self.payload(),reader()),
                    ('GET', ROOT_ROUTE+'/receipt'):lookup,
                    ('POST', ROOT_ROUTE+'/feedback'):lambda: desk.feedback(reader(),self.payload()),
                    ('POST', ROOT_ROUTE+'/confirmation'):lambda: desk.feedback(reader(),self.payload())}
        handler = handlers.get((self.command,path.path))
        if handler is not None:
            return handler()
        if path.path.startswith('/api/admin/') and path.path.count('/') == 3:
            return administer()
        raise Problem('route_missing','consult the route index',404)

    def respond(self):
        try:
            body = self.dispatch()
            self.send_json(200, body)
        except Problem as error:
            self.send_json(error.status, {'error': error.code, 'detail': str(error)})
        except (ValueError, TimeoutError):
            self.send_json(400, {'error': 'bad_request'})
        except (BrokenPipeError, ConnectionResetError):
            return

    do_GET = respond
    do_POST = respond


def reject_number(value):
    raise ValueError(f'{value} is not a JSON number')


def credentials():
    operator = os.getenv('SEARCH_OPERATOR_KEY') or None
    tokens = json.loads(os.getenv('SEARCH_READER_KEYS') or '{}')
    if not isinstance(tokens, dict) or any(not isinstance(key, str) or not key.isascii() or not key
                                           for key in tokens.values()):
        raise ValueError('SEARCH_READER_KEYS must map principal names to ASCII keys')
    if operator and not operator.isascii():
        raise ValueError('SEARCH_OPERATOR_KEY must be ASCII')
    if len(set(tokens.values())) != len(tokens) or (operator is not None and operator in tokens.values()):
        raise ValueError('reader and operator keys must be distinct')
    if 'reader' in tokens:
        raise ValueError('reader is reserved for anonymous public access')
    return operator, tokens
