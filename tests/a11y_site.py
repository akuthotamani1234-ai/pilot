"""A local site for the accessibility checks (W3): /good is built to pass, /bad has planted defects, one per rule:

  image-alt                    <img> without alt
  label                        an <input> without a label
  button-name                  an icon <button> without a name
  color-contrast               light-grey text on white
  focus-not-visible            outline:none on a link with no other focus style
  keyboard-unreachable         a visible link taken out of the Tab order (tabindex=-1)
  click-handler-not-keyboard   a <div onclick> a keyboard can't use
  /trap                        keyboard-trap: a field that sends focus back to itself
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GOOD = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Accessible page</title>
<style>a:focus, button:focus, input:focus { outline: 3px solid #1a5fb4; }</style></head>
<body><header><nav aria-label="Main"><a href="/good">Home</a> <a href="/good#about">About</a></nav></header>
<main><h1>Accessible page</h1>
<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" alt="Company logo" width="20" height="20">
<form><label for="email">E-mail</label> <input id="email" type="email" autocomplete="email">
<button type="button">Subscribe</button></form>
<p style="color:#222">Readable text with enough contrast.</p></main></body></html>"""

BAD = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Inaccessible page</title>
<style>a.plain:focus { outline: none; } </style></head>
<body><main><h1>Inaccessible page</h1>
<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" width="20" height="20">
<form><input id="q" type="text"> <button type="button"><svg width="10" height="10"></svg></button></form>
<p style="color:#d8d8d8;background:#fff">Very light text that is hard to read.</p>
<a class="plain" href="/good">Plain link</a>
<a href="/good#hidden" tabindex="-1">Link out of the tab order</a>
<div onclick="location.href='/good'" style="cursor:pointer">Click-only control</div>
</main></body></html>"""

TRAP = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Trap</title>
<style>input:focus{outline:2px solid blue}</style></head><body><main><h1>Trap</h1>
<label for="a">First</label><input id="a">
<label for="b">Stuck</label><input id="b" onblur="setTimeout(() => this.focus(), 0)">
<label for="c">Never reached</label><input id="c"></main></body></html>"""


class _H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = {"/bad": BAD, "/trap": TRAP}.get(self.path.split("#")[0], GOOD).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class A11ySite:
    def __enter__(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
