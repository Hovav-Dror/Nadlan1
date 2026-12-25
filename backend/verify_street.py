"""Run python -m backend.verify_street. No browser or network required."""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

from .app import create_app


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.ids = Counter()
        self.tabs = []
        self.scripts = []
        self.jumps = set()
        self.links = set()
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "id" in attributes:
            self.ids[attributes["id"]] += 1
        if "data-tab" in attributes:
            self.tabs.append(attributes["data-tab"])
        if "data-jump" in attributes:
            self.jumps.add(attributes["data-jump"])
        if tag == "a":
            self.links.add(attributes.get("href"))
        if tag == "script" and "src" in attributes:
            self.scripts.append(attributes["src"])


def check():
    app = create_app()
    client = app.test_client()

    def get(path):
        with client.get(path, headers={"X-Forwarded-Prefix": "/nadlan"}) as response:
            assert response.status_code == 200, (path, response.status_code)
            return response.data

    original = get("/classic")
    assert original == (Path(app.config["PROJECT_ROOT"]) / "frontend/index.html").read_bytes()
    classic = Page(original.decode())
    assert "street-home" not in classic.ids
    assert "https://numbersguys.com/" in classic.links and "./" in classic.links
    for section in ("young-equity", "young-rent", "young-down"):
        assert "https://numbersguys.com/Invest1/#" + section in classic.links
    budget = original.split(b'id="panel-budget"', 1)[1].split(b'id="budget-form"', 1)[0]
    assert b'#young-equity' in budget and b'#young-rent' in budget
    assert "rent-guide" in classic.jumps
    main = get("/")
    for route in ("/", "/?deal_city=test&deal_record=123", "/street", "/street?view=example"):
        html = get(route)
        assert html == main
        # Also protect new controls without IDs, help text, export actions
        # and attributes added in parallel to the shared application.
        assert html.endswith(original.split(b"<body>", 1)[1])
        preview = Page(html.decode())
        assert {"classic", "./#budget", "./#about"} <= preview.links
        assert preview.tabs == classic.tabs and len(preview.tabs) >= 10
        assert not classic.ids - preview.ids
        assert max(preview.ids.values()) == 1
        extra = [s for s in preview.scripts if s.split("?", 1)[0] == "assets/street.js"]
        assert len(extra) == 1
        assert [s for s in preview.scripts if s not in extra] == classic.scripts
        for key in ("street-home", "street-tools", "atlas-map", "atlas-form", "street-form-slot",
                    "street-filters", "street-filter-entry", "street-sources", "atlas-more",
                    "filter-year-min", "analysis-address", "lookup-include-corrected",
                    "budget-more", "budget-geo", "budget-socio", "budget-sales-options",
                    "budget-include-partial", "budget-include-corrected", "budget-trend",
                    "budget-open-city", "budget-return", "budget-saved", "region-compare",
                    "region-include-corrected", "valuation-options", "mobile-workflow",
                    "analysis-options", "city-options", "compare-options", "gush-options",
                    "rent-guide"):
            assert key in preview.ids, key
    for extension in ("css", "js", "webp"):
        asset = get("/assets/street." + extension)
        assert asset
        if extension == "webp":
            assert asset[8:12] == b"WEBP"
    assert get("/classic") == original and get("/") == main
    print(f"Main page and /street preserve all {len(classic.tabs)} tabs and {len(classic.ids)} classic IDs.")


if __name__ == "__main__":
    check()
