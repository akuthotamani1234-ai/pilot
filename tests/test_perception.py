import pytest

from backend import perception

SCREEN = """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy rotation="0">
 <node class="android.widget.FrameLayout" package="org.example" bounds="[0,0][1080,2400]" clickable="false">
  <node class="android.widget.ImageButton" content-desc="Add task" clickable="true" bounds="[900,100][1060,220]"/>
  <node class="androidx.recyclerview.widget.RecyclerView" scrollable="true" bounds="[0,240][1080,2200]">
   <node class="android.widget.LinearLayout" clickable="true" bounds="[0,240][1080,400]">
    <node class="android.widget.TextView" text="Buy milk" bounds="[40,260][800,320]"/></node>
   <node class="android.widget.LinearLayout" clickable="true" bounds="[0,400][1080,560]">
    <node class="android.widget.TextView" text="Call Sam" bounds="[40,420][800,480]"/></node>
   <node class="android.widget.LinearLayout" clickable="true" bounds="[0,560][1080,720]">
    <node class="android.widget.TextView" text="Pay rent" bounds="[40,580][800,640]"/></node>
  </node>
  <node class="android.view.View" clickable="true" bounds="[100,2220][500,2380]"/>
  <node class="android.widget.EditText" password="true" text="secret" clickable="true" bounds="[600,2220][1000,2380]"/>
 </node>
</hierarchy>"""


def test_rows_take_their_names_from_child_views_and_the_screen_is_a_list():
    elements = perception.android_elements(SCREEN)
    fused = perception.fuse(elements, None, 1080, 2400)
    rows = [e for e in elements if e["label_source"] == "children"]
    assert [r["label"] for r in rows] == ["Buy milk", "Call Sam", "Pay rent"]
    assert fused["named_from_children"] == 3
    assert perception.classify(elements)["kind"] == "list"


def test_password_text_is_never_read_and_a_silent_control_is_labelled_from_pixels_inside_it():
    elements = perception.android_elements(SCREEN)
    assert all("secret" not in e["label"] for e in elements)
    ocr = {"lines": [
        {"text": "Archive", "confidence": 0.9, "box": [120 / 1080, 2260 / 2400, 300 / 1080, 60 / 2400]},
        {"text": "Weekly report", "confidence": 0.95, "box": [40 / 1080, 900 / 2400, 400 / 1080, 50 / 2400]},
    ]}
    fused = perception.fuse(elements, ocr, 1080, 2400)
    silent = next(e for e in elements if e["bounds"] == [100, 2220, 500, 2380])
    assert (silent["label"], silent["label_source"]) == ("Archive", "pixels")
    assert fused["recovered"] == 1
    # Drawn inside the list but exposed by no view: worth a reviewer's look.
    assert fused["unexposed_text"] == ["Weekly report"]


def test_text_outside_the_apps_own_controls_is_ignored():
    elements = perception.android_elements(SCREEN)
    ocr = {"lines": [{"text": "10:12", "confidence": 0.9, "box": [0.02, 0.005, 0.05, 0.01]}]}
    assert perception.fuse(elements, ocr, 1080, 2400)["unexposed_text"] == []


def test_single_large_text_box_is_an_editor_and_two_boxes_with_submit_are_a_form():
    editor = perception.android_elements(
        '<hierarchy><node class="android.widget.EditText" text="" bounds="[0,200][1080,1600]"/>'
        '<node class="android.widget.Button" text="Save" clickable="true" bounds="[0,1700][300,1800]"/></hierarchy>')
    assert perception.classify(editor)["kind"] == "editor"
    form = perception.android_elements(
        '<hierarchy><node class="android.widget.EditText" text="Email" bounds="[0,200][1080,300]"/>'
        '<node class="android.widget.EditText" text="Name" bounds="[0,320][1080,420]"/>'
        '<node class="android.widget.Button" text="Sign in" clickable="true" bounds="[0,500][300,600]"/></hierarchy>')
    assert perception.classify(form)["kind"] == "form"


def test_text_changes_report_what_appeared_and_disappeared():
    assert perception.text_changes(["Inbox", "Buy milk"], ["Inbox", "Buy milk", "Call Sam"]) == {
        "appeared": ["Call Sam"], "disappeared": []}


@pytest.mark.skipif(not perception.ocr_available(), reason="needs macOS Vision and swiftc")
def test_on_device_reader_reads_rendered_text(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 600, "height": 200})
        page.set_content("<h1 style='font:48px sans-serif'>Create task</h1>")
        image = page.screenshot()
        browser.close()
    result = perception.read_text(image)
    assert any("Create task" in line["text"] for line in result["lines"])
    box = next(line["box"] for line in result["lines"] if "Create task" in line["text"])
    assert 0 <= box[0] < 0.5 and 0 <= box[1] < 0.6
