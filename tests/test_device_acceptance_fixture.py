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

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "button" and "data-target" in fields:
            self.targets.append(fields["data-target"])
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

    def test_offline_no_external_references_and_deny_network(self):
        self.assertEqual([], self.page.external_references)
        self.assertIn("default-src 'none'", self.page.csp)
        self.assertIn("connect-src 'none'", self.page.csp)


if __name__ == "__main__":
    unittest.main()
