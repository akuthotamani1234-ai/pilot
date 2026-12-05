"""A local sign-up form for the test-design techniques (W10). /good checks its limits right; /bad has the planted
off-by-one defects a boundary test must catch (an equivalence-class test with a mid-range value does not):

  Nickname   minlength 4, maxlength 12 - /bad also refuses a nickname of EXACTLY 4 characters (length <= 4)
  Age        min 18, max 65            - /bad also refuses EXACTLY 65 (value >= 65)
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Club sign-up</title></head><body>
<main><h1>Club sign-up</h1>
<form id="signup" method="post" action="/join">
<p><label for="nick">Nickname</label> <input id="nick" name="nick" type="text" required minlength="4" maxlength="12"></p>
<p><label for="age">Age</label> <input id="age" name="age" type="number" required min="18" max="65"></p>
<p><label for="mail">Email</label> <input id="mail" name="mail" type="email" required></p>
<p><button type="submit">Join the club</button></p>
</form>
<script>
const BAD = __BAD__;
const nick = document.getElementById('nick'), age = document.getElementById('age');
nick.addEventListener('input', () => nick.setCustomValidity(BAD && nick.value.length <= 4 && nick.value.length >= 1
  ? 'Nickname too short' : ''));
age.addEventListener('input', () => age.setCustomValidity(BAD && Number(age.value) >= 65 ? 'Too old' : ''));
</script></main></body></html>"""


class _H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGE.replace("__BAD__", "true" if self.path.startswith("/bad") else "false").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.send_response(303)
        self.send_header("Location", "/thanks")
        self.end_headers()

    def log_message(self, *a):
        pass


class TechniqueSite:
    def __enter__(self):
        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._srv.server_address[1]}"
        return self

    def __exit__(self, *a):
        self._srv.shutdown()
        self._srv.server_close()
