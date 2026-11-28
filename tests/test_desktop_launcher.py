from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def test_desktop_launcher_has_password_fields_for_both_integrations():
    html = (ROOT / "desktop/index.html").read_text(encoding="utf-8")

    assert 'type="file"' not in html
    for field, label in (("bailian-api-key", "百炼 API Key"), ("seerfar-api-key", "Seerfar API Key")):
        assert f'<label for="{field}">{label}</label>' in html
        assert f'<input id="{field}" type="password"' in html
