"""A local site for the drag-and-drop checks (R2). /good does it right; /bad has the planted defects:

  drop area     'Task A' dragged onto 'Done' (HTML5 drag events) - /bad removes it from 'To do' but never adds it
                to 'Done': the item is lost
  sortable list a ranking of 4 items, reordered by following the pointer (no HTML5 drag events, like drag libraries)
                - /bad inserts a copy and keeps the original: an item is duplicated
  locked area   'Archive (locked)' says it takes no drops (aria-disabled) - /badlock takes the item all the same
  outside       an item dropped outside every drop area stays where it was - /badlose deletes it
  /badorder     the sortable list keeps every item once, but the dragged item lands first and the others swap places
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Board</title>
<style>ul{list-style:none;padding:0;width:260px} li{border:1px solid #888;margin:4px;padding:8px;background:#fff;
user-select:none} #done{min-height:80px;border:2px dashed #555;width:260px;padding:6px}</style></head><body>
<main><h1>Board</h1>
<h2>To do</h2><ul id="todo"><li id="task-a" draggable="true">Task A</li></ul>
<h2>Done</h2><div id="done" class="dropzone" aria-label="Done">Drop finished tasks here</div>
<h2>Archive</h2><div id="archive" class="dropzone locked" aria-disabled="true" aria-label="Archive (locked)">Archive
(locked)</div>
<h2>Ranking</h2>
<ol id="rank"><li class="sortable-item">Apples</li><li class="sortable-item">Bananas</li>
<li class="sortable-item">Cherries</li><li class="sortable-item">Dates</li></ol>
<script>
const BAD = __BAD__, LOCK = __LOCK__, LOSE = __LOSE__, ORDER = __ORDER__;
const done = document.getElementById('done'), archive = document.getElementById('archive');
document.getElementById('task-a').addEventListener('dragstart', (e) => e.dataTransfer.setData('text/plain', 'task-a'));
document.getElementById('task-a').addEventListener('dragend', (e) => {
  if (LOSE && e.dataTransfer.dropEffect === 'none') e.target.remove();  // (planted: a drop outside loses the item)
});
archive.addEventListener('dragover', (e) => { if (LOCK) e.preventDefault(); });  // (locked: no drop - unless planted)
archive.addEventListener('drop', (e) => {
  e.preventDefault();
  const item = document.getElementById(e.dataTransfer.getData('text/plain'));
  if (item && LOCK) { archive.textContent = ''; archive.appendChild(item); }
});
done.addEventListener('dragover', (e) => e.preventDefault());
done.addEventListener('drop', (e) => {
  e.preventDefault();
  const item = document.getElementById(e.dataTransfer.getData('text/plain'));
  if (!item) return;
  item.remove();
  if (!BAD) { done.textContent = ''; done.appendChild(item); }
});
// a pointer-following sortable list (no HTML5 drag events)
const rank = document.getElementById('rank');
let held = null;
rank.addEventListener('pointerdown', (e) => { held = e.target.closest('li'); });
document.addEventListener('pointerup', (e) => {
  if (!held) return;
  const over = document.elementFromPoint(e.clientX, e.clientY);
  const target = over && over.closest('#rank li');
  if (target && target !== held) {
    if (BAD) rank.insertBefore(held.cloneNode(true), target.nextSibling);
    else if (ORDER) { rank.insertBefore(held, rank.firstChild); rank.insertBefore(rank.children[2], rank.children[1]); }
    else rank.insertBefore(held, target.nextSibling);
  }
  held = null;
});
</script></main></body></html>"""


class _H(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        flags = {"__BAD__": path == "/bad", "__LOCK__": path == "/badlock", "__LOSE__": path == "/badlose",
                 "__ORDER__": path == "/badorder"}
        body = PAGE
        for k, v in flags.items():
            body = body.replace(k, "true" if v else "false")
        body = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class DragSite:
    def __enter__(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
