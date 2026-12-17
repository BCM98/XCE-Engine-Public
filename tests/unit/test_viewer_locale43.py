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
