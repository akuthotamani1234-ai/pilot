"""The soft keyboard's window is not a dialog: app controls behind it stay usable.

Seen live on Fossify Notes with Gboard (run android_20261218_222038_cf41c6): Gboard's root view carries
android:id/parentPanel, so every app control was marked outside an active dialog and replay found no Search button.
"""
from backend.android import extract_screen, safe_navigation_elements

APP = """
  <node class="android.widget.FrameLayout" package="org.fossify.notes" bounds="[0,0][1080,2400]" displayed="true">
    <node class="android.widget.Button" package="org.fossify.notes" resource-id="org.fossify.notes:id/open_search"
          content-desc="Search" clickable="true" enabled="true" displayed="true" bounds="[721,83][848,209]"/>
    <node class="android.widget.EditText" package="org.fossify.notes" resource-id="org.fossify.notes:id/text_note_view"
          text="" clickable="true" enabled="true" focused="true" displayed="true" bounds="[0,231][1080,1517]"/>
  </node>"""

KEYBOARD = """
  <node class="android.widget.LinearLayout" package="com.google.android.inputmethod.latin"
        resource-id="android:id/parentPanel" displayed="true" bounds="[0,1517][1080,2400]">
    <node class="android.widget.FrameLayout" package="com.google.android.inputmethod.latin"
          resource-id="android:id/inputArea" displayed="true" bounds="[0,1517][1080,2400]"/>
  </node>"""

DIALOG = """
  <node class="android.widget.FrameLayout" package="org.fossify.notes" resource-id="android:id/parentPanel"
        displayed="true" bounds="[100,800][980,1400]">
    <node class="android.widget.Button" package="org.fossify.notes" resource-id="android:id/button1" text="OK"
          clickable="true" enabled="true" displayed="true" bounds="[700,1300][950,1380]"/>
  </node>"""


def screen(*windows):
    return extract_screen("<hierarchy>" + "".join(windows) + "</hierarchy>", "org.fossify.notes", "emulator-5554")


def search_button(result):
    return next(e for e in result["elements"] if e.get("resource_id") == "org.fossify.notes:id/open_search")


def test_keyboard_window_does_not_hide_app_controls_behind_a_dialog():
    result = screen(APP, KEYBOARD)
    assert search_button(result)["outside_active_dialog"] is False
    assert [e["resource_id"] for e in safe_navigation_elements(result)] == ["org.fossify.notes:id/open_search"]


def test_a_real_dialog_still_blocks_controls_behind_it():
    result = screen(APP, DIALOG, KEYBOARD)
    assert search_button(result)["outside_active_dialog"] is True


def test_an_app_under_test_named_like_a_keyboard_keeps_its_own_dialogs():
    named = lambda xml: xml.replace("org.fossify.notes", "com.example.keyboardshop")
    result = extract_screen("<hierarchy>" + named(APP) + named(DIALOG) + "</hierarchy>", "com.example.keyboardshop",
                            "emulator-5554")
    button = next(e for e in result["elements"] if e.get("resource_id", "").endswith(":id/open_search"))
    assert button["outside_active_dialog"] is True
