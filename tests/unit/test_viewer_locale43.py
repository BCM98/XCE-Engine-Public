from html.parser import HTMLParser
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]


def test_three_viewer_all_own_labels_in_each_locale():
    html = (ROOT / 'adapters/web40/preview3d.html').read_text(encoding='utf8')
    script = (ROOT / 'adapters/web40/preview3d.js').read_text(encoding='utf8')
    catalog = json.loads((ROOT / 'distribution/locales43.json').read_bytes())
    keys = set(re.findall(r'data-xce-(?:key|aria|alt)="(viewer\.[a-zA-Z]+)"', html))
    keys |= {'viewer.' + name for name in re.findall(r"t\('([a-zA-Z]+)',", script)}
    keys |= {'viewer.' + name for name in re.findall(r"\['(?:Idle|Bow|Walk|Look|Breath|Trot)','(clip[a-zA-Z]+)'\]", script)}
    assert len(keys) == 29
    assert {'viewer.playback', 'viewer.speed', 'viewer.loop', 'viewer.timeStatus'} <= keys
    assert set(catalog) == {'vi', 'en', 'zh-Hans'}
    assert 'data-t=' not in html and 'xcePhrase' not in script
    for key in sorted(keys):
        local = [catalog[lang][key] for lang in catalog]
        assert all(text.strip() for text in local), key
        assert len(set(local)) == 3, (key, local)
    assert [catalog[l]['viewer.download'] for l in ('vi','en','zh-Hans')] == ['Tải GLB', 'Download GLB', '下载 GLB']
    for lang in catalog:
        assert {'{current}', '{duration}'} <= set(re.findall(r'\{\w+\}', catalog[lang]['viewer.timeStatus']))
    assert "data-xce-alt" in (ROOT / 'distribution/i18n43.js').read_text(encoding='utf8')


def test_studio_github_support_is_one_optional_localized_link():
    class SupportLink(HTMLParser):
        def __init__(self):
            super().__init__()
            self.footer = False
            self.matches = []
            self.labels = []
            self.in_support = False

        def handle_starttag(self, tag, attributes):
            attrs = dict(attributes)
            if tag == "footer":
                self.footer = True
            if attrs.get("id") == "githubSupport":
                assert tag == "a" and self.footer
                self.matches.append(attrs)
                self.in_support = True

        def handle_endtag(self, tag):
            if tag == "footer":
                self.footer = False
            if tag == "a":
                self.in_support = False

        def handle_data(self, value):
            if self.in_support:
                self.labels.append(value)

    studio = (ROOT / "studio/study41.html").read_text(encoding="utf8")
    catalog = json.loads((ROOT / "distribution/locales43.json").read_bytes())
    parser = SupportLink()
    parser.feed(studio)
    link, = parser.matches
    assert set(link) == {
        "id", "href", "target", "rel", "referrerpolicy", "data-xce-key",
        "data-support-en", "data-support-zh",
    }
    assert link["href"] == "https://github.com/BCM98/XCE-Engine-Public"
    assert link["target"] == "_blank"
    assert set(link["rel"].split()) == {"noopener", "noreferrer"}
    assert link["referrerpolicy"] == "no-referrer"
    assert link["data-xce-key"] == "studio.supportGithub"
    actual = {"vi": "".join(parser.labels),
              "en": link["data-support-en"], "zh-Hans": link["data-support-zh"]}
    for lang, optional in (("vi", "tùy chọn"), ("en", "optional"), ("zh-Hans", "可选")):
        assert actual[lang] == catalog[lang]["studio.supportGithub"]
        assert optional in actual[lang]
    assert not re.search(r"(?i)(?:fetch|window\.open)\s*\([^)]*github", studio)
