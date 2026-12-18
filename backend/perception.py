"""Local screen perception: what a tester sees, computed on this computer only.

The layers run cheapest first, and each later layer only fills gaps the earlier ones left:

1. Structure: the Android accessibility XML gives roles, labels and bounds.
2. On-device text: Apple's Vision framework reads the pixels (macOS, no download, no network).
3. Fusion: an interactive element with no label takes the text drawn inside its bounds, marked as read
   from pixels so a reviewer can tell it apart from a label the app declared.
4. Screen kind: list, form, search, dialog, settings, detail or empty, with the evidence for it.

Nothing here decides a verdict. It gives the planner and the review queue names for what is on screen.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from xml.etree import ElementTree

SOURCE = Path(__file__).with_name("ocr_vision.swift")
OCR_TIMEOUT_S = 20
COMPILE_TIMEOUT_S = 240
MIN_CONFIDENCE = 0.3
_compile_lock = threading.Lock()


class PerceptionUnavailable(RuntimeError):
    """On-device text reading is not possible on this machine."""


def _cache_dir() -> Path:
    base = os.environ.get("QPILOT_CACHE") or (Path.home() / "Library" / "Caches" / "qpilot")
    return Path(base)


def ocr_available() -> bool:
    return sys.platform == "darwin" and SOURCE.exists() and bool(shutil.which("swiftc"))


def _binary() -> Path:
    """Compile the Vision helper once per source version; later calls reuse it."""
    if not ocr_available():
        raise PerceptionUnavailable("On-device text reading needs macOS with the Swift toolchain")
    digest = hashlib.sha256(SOURCE.read_bytes()).hexdigest()[:16]
    target = _cache_dir() / f"ocr_vision-{digest}"
    if target.exists():
        return target
    with _compile_lock:
        if target.exists():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".partial")
        try:
            subprocess.run(["swiftc", "-O", str(SOURCE), "-o", str(partial)], check=True,
                           capture_output=True, timeout=COMPILE_TIMEOUT_S)
        except (subprocess.SubprocessError, OSError) as error:
            partial.unlink(missing_ok=True)
            raise PerceptionUnavailable("Could not build the on-device text reader") from error
        partial.replace(target)
    return target


def read_text(image: bytes | str | Path, *, fast: bool = False) -> dict:
    """Recognised lines with normalised top-left boxes: {"width", "height", "lines": [{text, confidence, box}]}."""
    binary = _binary()
    with tempfile.TemporaryDirectory(prefix="qpilot-ocr-") as folder:
        if isinstance(image, (bytes, bytearray)):
            path = Path(folder) / ("frame.jpg" if image[:3] == b"\xff\xd8\xff" else "frame.png")
            path.write_bytes(image)
        else:
            path = Path(image)
        try:
            done = subprocess.run([str(binary), str(path), *(["fast"] if fast else [])],
                                  capture_output=True, timeout=OCR_TIMEOUT_S)
        except subprocess.TimeoutExpired as error:
            raise PerceptionUnavailable("On-device text reading timed out") from error
    if done.returncode != 0:
        raise PerceptionUnavailable("On-device text reading failed")
    result = json.loads(done.stdout)
    result["lines"] = [line for line in result["lines"]
                       if line["confidence"] >= MIN_CONFIDENCE and line["text"].strip()]
    return result


BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
ROLES = (
    ("edittext", "textbox"), ("autocompletetextview", "textbox"), ("searchview", "search"),
    ("switch", "switch"), ("checkbox", "checkbox"), ("radiobutton", "radio"), ("seekbar", "slider"),
    ("spinner", "dropdown"), ("imagebutton", "button"), ("button", "button"), ("recyclerview", "list"),
    ("listview", "list"), ("gridview", "list"), ("scrollview", "scroll"), ("webview", "web"),
    ("imageview", "image"), ("textview", "text"),
)


def _role(node) -> str:
    cls = (node.get("class") or "").lower()
    for marker, role in ROLES:
        if marker in cls:
            return role
    if node.get("clickable") == "true":
        return "button"
    return "group"


def android_elements(xml: str) -> list[dict]:
    """Every visible node with its own label, bounds and what a user can do with it."""
    elements = []
    for node in ElementTree.fromstring(xml).iter():
        match = BOUNDS.fullmatch(node.get("bounds") or "")
        if not match:
            continue
        x1, y1, x2, y2 = map(int, match.groups())
        if x2 <= x1 or y2 <= y1 or node.get("visible-to-user") == "false":
            continue
        password = node.get("password") == "true"
        label = "" if password else (node.get("text") or node.get("content-desc") or "").strip()
        elements.append(dict(
            role=_role(node), label=label[:120], label_source="app" if label else "",
            hint=(node.get("hint") or "").strip()[:120], resource_id=node.get("resource-id") or "",
            bounds=[x1, y1, x2, y2], password=password,
            clickable=node.get("clickable") == "true", scrollable=node.get("scrollable") == "true",
            checked=node.get("checked") == "true" if node.get("checkable") == "true" else None,
            enabled=node.get("enabled") != "false", cls=node.get("class") or ""))
    return elements


def _inside(box, bounds, width, height) -> bool:
    x, y, w, h = box
    cx, cy = (x + w / 2) * width, (y + h / 2) * height
    return bounds[0] <= cx <= bounds[2] and bounds[1] <= cy <= bounds[3]


def fuse(elements: list[dict], ocr: dict | None, width: int, height: int) -> dict:
    """Label silent controls from the pixels inside them and list text the structure never exposed."""
    lines = (ocr or {}).get("lines", [])
    # Only text drawn inside the app's own content counts: the status bar and the soft keyboard belong to
    # other windows, and the full-window root would otherwise cover them too.
    area = width * height or 1
    content = [e["bounds"] for e in elements if e["role"] != "group"
               and (e["bounds"][2] - e["bounds"][0]) * (e["bounds"][3] - e["bounds"][1]) < 0.9 * area]
    lines = [line for line in lines if any(_inside(line["box"], b, width, height) for b in content)]
    recovered = named = 0
    for element in elements:
        interactive = element["clickable"] or element["role"] in ("button", "textbox", "switch", "checkbox", "radio")
        if element["label"] or element["password"] or not interactive:
            continue
        b = element["bounds"]
        children = [e["label"] for e in elements if e is not element and e["label"] and e["label_source"] == "app"
                    and b[0] <= e["bounds"][0] and e["bounds"][2] <= b[2] and b[1] <= e["bounds"][1] and e["bounds"][3] <= b[3]]
        if children:
            # A row whose text lives in its child views: the app did declare it, one level down.
            element["label"], element["label_source"] = " ".join(children)[:120], "children"
            named += 1
            continue
        inside = [line for line in lines if _inside(line["box"], element["bounds"], width, height)]
        if inside:
            element["label"] = " ".join(line["text"] for line in inside)[:120]
            element["label_source"] = "pixels"
            element["label_confidence"] = round(min(line["confidence"] for line in inside), 2)
            recovered += 1
    known = set(_words(" ".join(e["label"] for e in elements if e["label"])))
    unexposed = [line["text"] for line in lines
                 if (words := _words(line["text"])) and sum(w in known for w in words) / len(words) < 0.6]
    silent = [e for e in elements if (e["clickable"] or e["role"] == "button") and not e["label"]]
    return dict(named_from_children=named, recovered=recovered, silent_controls=len(silent),
                unexposed_text=unexposed[:40])


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]{2,}", text.lower())


SUBMIT = re.compile(r"\b(save|submit|done|create|add|ok|sign in|log in|continue|next|send)\b", re.I)
SEARCH = re.compile(r"search|find|filter", re.I)
EMPTY = re.compile(r"\b(no (items|results|notes|tasks|data)|nothing (here|yet)|empty|get started)\b", re.I)


def classify(elements: list[dict], texts: list[str] | None = None) -> dict:
    """The kind of screen, its confidence and the evidence, so a reviewer can disagree with it."""
    texts = texts or []
    boxes = [e for e in elements if e["role"] == "textbox"]
    toggles = [e for e in elements if e["role"] in ("switch", "checkbox")]
    lists = [e for e in elements if e["role"] == "list" or (e["scrollable"] and e["role"] in ("scroll", "group"))]
    buttons = [e for e in elements if e["role"] == "button" or e["clickable"]]
    words = " ".join([e["label"] for e in elements] + [e["hint"] for e in elements] + texts)
    rows = 0
    if lists:
        outer = lists[0]["bounds"]
        heights = {}
        for e in elements:
            b = e["bounds"]
            if e["clickable"] and e is not lists[0] and outer[0] <= b[0] and b[2] <= outer[2] and outer[1] <= b[1] and b[3] <= outer[3]:
                heights.setdefault(round((b[3] - b[1]) / 8), []).append(e)
        rows = max((len(v) for v in heights.values()), default=0)
    scores = {
        "dialog": 0.9 if any("dialog" in e["cls"].lower() for e in elements) else 0,
        "search": 0.8 if any(SEARCH.search(" ".join([e["label"], e["hint"], e["resource_id"]])) for e in boxes)
                  or any(e["role"] == "search" for e in elements) else 0,
        "form": 0.85 if len(boxes) >= 2 else 0.7 if boxes and any(
            SUBMIT.search(b["label"]) and b["bounds"][1] >= boxes[0]["bounds"][3] for b in buttons) else 0,
        "settings": 0.8 if len(toggles) >= 3 else 0,
        "list": 0.85 if rows >= 3 else 0,
        "empty": 0.6 if EMPTY.search(words) and rows < 2 else 0,
    }
    width = max((e["bounds"][2] for e in elements), default=1)
    height = max((e["bounds"][3] for e in elements), default=1)
    large = [b for b in boxes if (b["bounds"][2] - b["bounds"][0]) * (b["bounds"][3] - b["bounds"][1]) > 0.3 * width * height]
    if len(boxes) == 1 and large:
        scores["editor"] = 0.9
    kind, score = max(scores.items(), key=lambda item: item[1])
    evidence = dict(textboxes=len(boxes), toggles=len(toggles), list_rows=rows, buttons=len(buttons))
    if score == 0:
        kind, score = ("detail", 0.5) if len(texts) + sum(1 for e in elements if e["label"]) >= 4 else ("unknown", 0.2)
    return dict(kind=kind, confidence=score, evidence=evidence)


def perceive_android(xml: str, image: bytes | None = None) -> dict:
    """One screen as a tester would describe it, with numbered marks for every labelled control."""
    elements = android_elements(xml)
    width = max((e["bounds"][2] for e in elements), default=0)
    height = max((e["bounds"][3] for e in elements), default=0)
    ocr, note = None, ""
    if image is not None:
        try:
            ocr = read_text(image)
            width, height = ocr["width"], ocr["height"]
        except PerceptionUnavailable as error:
            note = str(error)
    fusion = fuse(elements, ocr, width, height)
    marks = [dict(mark=i + 1, role=e["role"], label=e["label"], source=e["label_source"], bounds=e["bounds"])
             for i, e in enumerate(e for e in elements if e["label"] and (e["clickable"] or e["role"] in
                                   ("button", "textbox", "switch", "checkbox", "radio", "dropdown")))]
    return dict(screen=classify(elements, fusion["unexposed_text"]), marks=marks, fusion=fusion,
                ocr_lines=len((ocr or {}).get("lines", [])), note=note)


def text_changes(before: list[str], after: list[str]) -> dict:
    """What appeared and disappeared between two readings of the screen, ignoring order and repeats."""
    old, new = {t.strip() for t in before if t.strip()}, {t.strip() for t in after if t.strip()}
    return dict(appeared=sorted(new - old)[:20], disappeared=sorted(old - new)[:20])
