"""End-to-end smoke test using an isolated database and a real local HTTP server."""
import http.cookiejar
import re
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor
import app


class PracticalTest(unittest.TestCase):
    def test_library_workflow(self):
        original = app.DATABASE
        with tempfile.TemporaryDirectory() as temp:
            app.DATABASE = Path(temp) / 'test.db'
            self.addCleanup(setattr, app, 'DATABASE', original)
            app.initialize()
            server = app.HTTPServer(('127.0.0.1', 0), app.Handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            base = 'http://127.0.0.1:' + str(server.server_port)
            client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))

            def get(path):
                with client.open(base + path) as response:
                    return response.read().decode('utf-8-sig')

            def submit(action, **fields):
                token = re.search('name="token" value="([^"]+)"', get('/')).group(1)
                payload = urlencode(dict(fields, token=token, action=action)).encode()
                with client.open(base + '/', payload) as response:
                    return response.read().decode()

            self.assertIn('Kernighan', get('/?q=programming'))
            self.assertIn('Signed in.', submit('login', name='student', password='Library@123'))
            self.assertIn('Reservation added', submit('hold', book=2))
            self.assertIn('cannot perform', submit('issue', copy=2, member='student'))
            submit('logout')
            submit('login', name='admin', password='Library@123')
            self.assertIn('Next reservation belongs', submit('issue', copy=2, member='faculty'))
            self.assertIn('Issued copy 2', submit('issue', copy=2, member='student'))
            self.assertIn('Renewed loan 2', submit('renew', id=2))
            self.assertIn('Fine ₹6', submit('return', id=1))
            self.assertIn('Cash receipt R-1', submit('pay', id=1))
            self.assertIn('No outstanding balance', submit('pay', id=1))
            self.assertIn('Received copy', submit('book', title='Discrete Maths', author='Rosen', subject='Maths', shelf='C-01'))
            for tab in ['stock','desk','admin','reports']:
                self.assertIn('JECRC', get('/?tab='+tab))
            self.assertIn('6,6', get('/report.csv'))
            app.initialize()
            self.assertIn('Discrete Maths', get('/?q=Rosen'))


if __name__ == '__main__':
    unittest.main()
