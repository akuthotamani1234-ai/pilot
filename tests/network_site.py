"""A local site for the network checks (W5). Both pages load their items from /api/items with fetch():

  /good  waits as long as it takes, shows "Could not load the items - try again" on an error, keeps its page
  /bad   planted defects: gives up after 500 ms and wipes the page (content lost on a slow network); no error handling
         (an uncaught error when the request fails); its 300 ms poll wipes the page when the network is gone
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GOOD = """<!doctype html><html><head><title>Items</title></head><body><h1>Our items</h1>
<p>Everything we sell, loaded from our server, with prices and stock information for each item.</p>
<ul id="items"><li>loading…</li></ul><p id="msg"></p>
<script>
fetch('/api/items').then(r => r.json()).then(items => {
  document.getElementById('items').innerHTML = items.map(i => '<li>' + i + '</li>').join('');
}).catch(() => { document.getElementById('msg').textContent = 'Could not load the items - try again'; });
</script></body></html>"""

BAD = """<!doctype html><html><head><title>Items</title></head><body><h1>Our items</h1>
<p>Everything we sell, loaded from our server, with prices and stock information for each item.</p>
<ul id="items"><li>loading…</li></ul>
<script>
const ctl = new AbortController();
const t = setTimeout(() => { ctl.abort(); document.body.innerHTML = ''; }, 500);  // gives up early, wipes the page
fetch('/api/items', {signal: ctl.signal}).then(r => r.json()).then(items => {
  clearTimeout(t);
  document.getElementById('items').innerHTML = items.map(i => '<li>' + i + '</li>').join('');
});                                                                       // no .catch: uncaught error on failure
setInterval(() => { if (!navigator.onLine) document.body.innerHTML = ''; }, 300);  // wipes the page when offline
</script></body></html>"""


class _H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/items"):
            body, kind = b'["Red mug", "Blue mug", "Green mug"]', "application/json"
        else:
            body, kind = (BAD if self.path.startswith("/bad") else GOOD).encode(), "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class NetworkSite:
    def __enter__(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
