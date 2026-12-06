"""The web build carries this app's name, not the Flutter template's."""

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "client" / "web"


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def test_the_tab_title_is_the_app_name():
    assert "<title>Document chat</title>" in read("index.html")


def test_the_page_description_says_what_the_app_does():
    assert 'content="Ask questions about a set of documents' in read("index.html")


def test_the_installed_app_has_the_same_name():
    manifest = read("manifest.json")
    assert '"name": "Document chat"' in manifest
    assert '"short_name": "Document chat"' in manifest


def test_no_flutter_template_metadata_is_left():
    for name in ("index.html", "manifest.json"):
        text = read(name)
        assert "A new Flutter project" not in text, name
        assert "python_ai_client" not in text, name
