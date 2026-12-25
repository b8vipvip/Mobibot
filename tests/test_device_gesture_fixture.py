"""Static safety checks for the offline synthetic gesture fixture."""
import unittest
from html.parser import HTMLParser
from pathlib import Path


class GestureFixtureParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.references = []
        self.csp = ""

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if "id" in fields:
            self.ids.add(fields["id"])
        for key in ("src", "href", "action"):
            if key in fields:
                self.references.append(fields[key])
        if tag == "meta" and fields.get("http-equiv") == "Content-Security-Policy":
            self.csp = fields.get("content", "")


class GestureFixtureTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(__file__).parent / "fixtures" / "device_gestures.html"
        self.source = self.path.read_text(encoding="utf-8")
        self.parser = GestureFixtureParser()
        self.parser.feed(self.source)

    def test_offline_no_external_links_or_form_actions(self):
        self.assertEqual([], self.parser.references)
        self.assertIn("default-src 'none'", self.parser.csp)
        self.assertIn("connect-src 'none'", self.parser.csp)
        self.assertIn("form-action 'none'", self.parser.csp)

    def test_visible_surface_controls_and_cancellation_handlers(self):
        self.assertTrue({"surface", "result", "reset"} <= self.parser.ids)
        for event in ("pointerdown", "pointermove", "pointerup", "pointercancel",
                      "lostpointercapture", "pagehide"):
            self.assertIn(event, self.source)
        self.assertIn("performance.now()", self.source)
        self.assertNotIn("localStorage", self.source)
        self.assertNotIn("sessionStorage", self.source)


if __name__ == "__main__":
    unittest.main()
