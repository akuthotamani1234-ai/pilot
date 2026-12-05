"""A local site for the interaction checks (W6). /good does it right; /bad has the planted defects:

  confirm box   'Reset filters' asks "Reset all filters?" - /bad resets them even when Cancel is pressed
  file upload   accept="image/png" - /good clears a wrong file and says "File type not allowed"; /bad keeps it silently
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Gallery settings</title></head><body>
<main><h1>Gallery settings</h1>
<p>Filters: <span id="filters">colour, size, price</span></p>
<button id="reset" type="button">Reset filters</button>
<label for="pic">Your picture (PNG)</label> <input id="pic" type="file" accept="image/png">
<p id="note" role="status"></p>
<script>
document.getElementById('reset').addEventListener('click', () => {
  const yes = confirm('Reset all filters?');
  if (yes || __IGNORE_ANSWER__) document.getElementById('filters').textContent = 'none';
});
document.getElementById('pic').addEventListener('change', (e) => {
  const f = e.target.files[0];
  if (__CHECK_TYPE__ && f && f.type !== 'image/png') { e.target.value = ''; document.getElementById('note').textContent = 'File type not allowed'; }
  else if (f) document.getElementById('note').textContent = 'Chosen: ' + f.name;
});
</script></main></body></html>"""


class _H(BaseHTTPRequestHandler):
    def do_GET(self):
        bad = self.path.startswith("/bad")
        body = PAGE.replace("__IGNORE_ANSWER__", "true" if bad else "false") \
                   .replace("__CHECK_TYPE__", "false" if bad else "true").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class InteractionSite:
    def __enter__(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
