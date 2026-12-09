"""Checks for the standalone photographic landing page."""
from html.parser import HTMLParser


class LandingParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.assets = set()
        self.anchors = set()
        self.sections = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "section":
            self.sections += 1
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if attrs.get("href", "").startswith("#"):
            self.anchors.add(attrs["href"][1:])
        for name in ("href", "src", "srcset"):
            value = attrs.get(name, "")
            if value.startswith("/static/"):
                self.assets.add(value.split("?")[0])


def test_landing_assets_and_interactive_sections(client):
    response = client.get("/")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    parser = LandingParser()
    parser.feed(html)
    assert parser.sections >= 10
    assert len(parser.ids) == len(set(parser.ids))
    assert parser.anchors <= set(parser.ids)
    assert {"living-building", "floor-info-title", "sensor-photo-value", "control-visual"} <= set(parser.ids)
    assert "/static/landing.js" in parser.assets
    assert "/static/landing.css" in parser.assets
    assert "/static/app.js" not in parser.assets
    photos = [path for path in parser.assets if path.endswith(".webp")]
    assert len(photos) == 7
    for path in parser.assets:
        asset = client.get(path)
        assert asset.status_code == 200, path
        if path.endswith(".webp"):
            assert asset.mimetype == "image/webp"
            assert asset.data[:4] == b"RIFF"
