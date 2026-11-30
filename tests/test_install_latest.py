"""install.sh picks the latest release even when the GitHub API refuses.

The anonymous API allows 60 requests an hour per address; past that it answers
403 and the one-liner used to fall back to the untested main branch silently.
These tests run latest_release_tag() against a local HTTP server standing in
for both the API and the github.com web redirect.
"""
import http.server
import subprocess
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTALL = ROOT / 'install.sh'


def extract(name):
    lines, out, inside = INSTALL.read_text().splitlines(), [], False
    for line in lines:
        if line.startswith(name + '() {'):
            inside = True
        if inside:
            out.append(line)
            if line == '}':
                break
    return '\n'.join(out)


class Server:
    """api: (status, body); web: None for no answer, else a redirect path or ''."""

    def __init__(self, api, web):
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path.startswith('/api/'):
                    status, body = api
                    self.send_response(status)
                    self.end_headers()
                    self.wfile.write(body.encode())
                elif web is None:
                    self.send_response(500)
                    self.end_headers()
                else:
                    # web: one redirect target, or a dict of path -> target for
                    # a chain. A path with no redirect is the final page.
                    hops = web if isinstance(web, dict) else {'/web/o/r/releases/latest': web}
                    if self.path in hops:
                        self.send_response(302)
                        self.send_header('Location', 'http://127.0.0.1:%d%s' % (outer.port, hops[self.path]))
                        self.end_headers()
                    else:
                        self.send_response(200)
                        self.end_headers()
                        self.wfile.write(b'<html></html>')

        self.httpd = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class LatestReleaseTagTest(unittest.TestCase):
    def run_lookup(self, api, web):
        server = Server(api, web)
        self.addCleanup(server.close)
        base = 'http://127.0.0.1:%d' % server.port
        script = '\n'.join([
            'set -u',
            'LUNA_REPO=o/r',
            'API_BASE=%s/api' % base,
            'WEB_BASE=%s/web' % base,
            extract('api_get'),
            extract('latest_release_tag'),
            'tag="$(latest_release_tag)"; rc=$?; printf "%s|%s" "$rc" "$tag"',
        ])
        out = subprocess.run(['bash', '-c', script], capture_output=True, text=True, timeout=30)
        rc, _, tag = out.stdout.partition('|')
        return int(rc), tag

    def test_api_answer_wins(self):
        self.assertEqual(self.run_lookup((200, '{"tag_name": "v1.2.3"}'), '/web/o/r/releases/tag/v9'),
                         (0, 'v1.2.3'))

    def test_rate_limited_api_falls_back_to_the_web_redirect(self):
        self.assertEqual(self.run_lookup((403, '{"message": "API rate limit exceeded"}'),
                                         '/web/o/r/releases/tag/v0.15.1'), (0, 'v0.15.1'))

    def test_renamed_repository_redirect_chain_is_followed(self):
        chain = {'/web/o/r/releases/latest': '/web/o/new/releases/latest',
                 '/web/o/new/releases/latest': '/web/o/new/releases/tag/v2.0.0'}
        self.assertEqual(self.run_lookup((403, '{}'), chain), (0, 'v2.0.0'))

    def test_no_published_release_is_status_1(self):
        self.assertEqual(self.run_lookup((404, '{}'), '/web/o/r/releases'), (1, ''))

    def test_unreachable_github_is_status_2(self):
        self.assertEqual(self.run_lookup((403, '{}'), None), (2, ''))

    def test_installer_refuses_to_install_main_when_github_cannot_be_asked(self):
        text = INSTALL.read_text()
        self.assertIn('could not look up the latest SLS Luna release', text)
        self.assertNotIn('or the GitHub API is unreachable); installing main', text)


if __name__ == '__main__':
    unittest.main()
