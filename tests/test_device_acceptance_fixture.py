"""Static safeguards for the offline, synthetic authorized-device exercise page."""

import unittest
from html.parser import HTMLParser
from pathlib import Path


class FixtureParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.targets = []
        self.external_references = []
        self.csp = ""
        self.ocr_buttons = []
        self.synthetic_input = None

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "button" and "data-target" in fields:
            self.targets.append(fields["data-target"])
        if tag == "button" and "data-ocr" in fields:
            self.ocr_buttons.append(fields["data-ocr"])
        if tag == "input" and fields.get("id") == "synthetic-input":
            self.synthetic_input = fields
        for key in ("src", "href", "action"):
            if key in fields:
                self.external_references.append(fields[key])
        if tag == "meta" and fields.get("http-equiv") == "Content-Security-Policy":
            self.csp = fields.get("content", "")


class DeviceAcceptanceFixtureTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parent / "fixtures" / "device_acceptance.html"
        self.page = FixtureParser()
        self.page.feed(path.read_text(encoding="utf-8"))

    def test_five_distinct_visible_targets(self):
        self.assertEqual(["A", "B", "C", "D", "E"], self.page.targets)

    def test_synthetic_ocr_slots_and_input_have_no_submission(self):
        self.assertEqual(["unique", "duplicate-a", "duplicate-b"], self.page.ocr_buttons)
        self.assertEqual("BASE", self.page.synthetic_input["value"])
        self.assertEqual("off", self.page.synthetic_input["autocomplete"])
        self.assertEqual("64", self.page.synthetic_input["maxlength"])
        self.assertIn("form-action 'none'", self.page.csp)

    def test_offline_no_external_references_and_deny_network(self):
        self.assertEqual([], self.page.external_references)
        self.assertIn("default-src 'none'", self.page.csp)
        self.assertIn("connect-src 'none'", self.page.csp)


if __name__ == "__main__":
    unittest.main()
