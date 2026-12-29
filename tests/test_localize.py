"""``nativ localize``: translate locale files without breaking the app."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from nativ import InsufficientCreditsError
from nativ._cli import main
from nativ._localize import LocalizeError, localize_file, placeholders, target_path


class FakeNativ:
    """Answers with ``[text]``, or with a scripted translation."""

    def __init__(self, answers=None, fail_after=None):
        self.answers = answers or {}
        self.fail_after = fail_after
        self.calls = []

    def translate_batch(self, texts, language, **options):
        if self.fail_after is not None and len(self.calls) >= self.fail_after:
            raise InsufficientCreditsError("Insufficient credits", status_code=402)
        self.calls.append((list(texts), language, options))
        return [SimpleNamespace(translated_text=self.answers.get(t, f"[{t}]")) for t in texts]

    def close(self):
        pass


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "locales").mkdir()

    def write(name, data, indent=2):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=indent, ensure_ascii=False), encoding="utf-8")

    def read(name):
        return json.loads((tmp_path / name).read_text(encoding="utf-8"))

    return SimpleNamespace(write=write, read=read, root=tmp_path)


def test_keys_order_and_other_values_are_kept(app):
    app.write("locales/en.json", {
        "home": {"title": "Welcome, {name}!", "steps": ["Sign up", "Invite people"]},
        "cart.items": "Items", "price": "{amount}", "version": 2, "beta": True, "link": "https://a.b/c",
    }, indent=4)
    client = FakeNativ()
    result = localize_file(client, "locales/en.json", "pt-BR", context="A shop")
    saved = app.read("locales/pt-BR.json")
    assert saved == {
        "home": {"title": "[Welcome, {name}!]", "steps": ["[Sign up]", "[Invite people]"]},
        "cart.items": "[Items]", "price": "{amount}", "version": 2, "beta": True, "link": "https://a.b/c",
    }
    assert list(saved) == ["home", "cart.items", "price", "version", "beta", "link"]
    assert '\n    "home"' in (app.root / "locales/pt-BR.json").read_text()
    assert (result.translated, result.kept, result.copied, result.requests) == (4, 0, 2, 1)
    texts, language, options = client.calls[0]
    assert language == "Portuguese (Brazil)" and options["target_language_code"] == "pt-BR"
    assert options["shared_context"] is True
    assert options["context"].startswith("A shop\nThese are interface strings")
    assert options["context_list"] == ["home.title", "home.steps.0", "home.steps.1", "cart.items"]


def test_running_again_only_pays_for_new_strings(app):
    app.write("locales/en.json", {"a": "One", "b": {"c": "Two", "d": "New"}})
    app.write("locales/fr.json", {"b": {"c": "Deux", "mine": "Garder"}, "a": "Un", "old": "Vieux"})
    client = FakeNativ()
    result = localize_file(client, "locales/en.json", "fr")
    assert client.calls[0][0] == ["New"] and result.kept == 2
    assert app.read("locales/fr.json") == {
        "a": "Un", "b": {"c": "Deux", "d": "[New]", "mine": "Garder"}, "old": "Vieux",
    }
    before = (app.root / "locales/fr.json").read_text()
    assert localize_file(client, "locales/en.json", "fr").requests == 0
    assert len(client.calls) == 1 and (app.root / "locales/fr.json").read_text() == before
    localize_file(client, "locales/en.json", "fr", force=True)
    assert client.calls[1][0] == ["One", "Two", "New"]


def test_broken_placeholders_are_left_out(app):
    app.write("locales/en.json", {"ok": "Hi {name}", "bad": "Hello {name}", "list": ["%d left"]})
    client = FakeNativ({"Hello {name}": "Bonjour {nom}", "%d left": "reste"})
    result = localize_file(client, "locales/en.json", "fr")
    assert app.read("locales/fr.json") == {"ok": "[Hi {name}]", "list": ["%d left"]}
    assert [item["key"] for item in result.left_out] == ["bad", "list.0"]
    assert "lost {name}" in result.left_out[0]["reason"]


def test_paid_work_is_saved_when_credits_run_out(app):
    app.write("locales/en.json", {f"k{n}": f"Text {n}" for n in range(510)})
    with pytest.raises(InsufficientCreditsError):
        localize_file(FakeNativ(fail_after=1), "locales/en.json", "fr")
    assert len(app.read("locales/fr.json")) == 500
    client = FakeNativ()
    localize_file(client, "locales/en.json", "fr")
    assert len(app.read("locales/fr.json")) == 510
    texts, _, options = client.calls[0]
    assert texts == [f"Text {n}" for n in range(500, 510)]
    assert options["context_list"] == [f"k{n}" for n in range(500, 510)]


def test_flutter_and_chrome_files(app):
    app.write("l10n/app_en.arb", {"@@locale": "en", "hi": "Hi", "@hi": {"description": "A greeting"}})
    client = FakeNativ()
    localize_file(client, "l10n/app_en.arb", "pt-BR")
    assert app.read("l10n/app_pt_BR.arb") == {"@@locale": "pt_BR", "hi": "[Hi]"}
    app.write("ext/_locales/en/messages.json", {"name": {"message": "My app $V$", "description": "Title"}})
    localize_file(client, "ext/_locales/en/messages.json", "fr")
    assert client.calls[1][0] == ["My app $V$"]
    assert app.read("ext/_locales/fr/messages.json") == {
        "name": {"message": "[My app $V$]", "description": "Title"},
    }


@pytest.mark.parametrize("source, translation, same", [
    ("Hi {name}", "Salut {name}", True),
    ("{n, plural, one {# item} other {# items by {user}}}",
     "{n, plural, one {# article} many {# articles} other {# articles de {user}}}", True),
    ("{n, plural, one {# item} other {# items}}", "{n} articles", False),
    ("%1$s of %2$s", "%2$s : %1$s", True),
    ("%s of %s", "%s", False),
    ("100% sure", "100 % sûr", True),
    ("{{ count }} left", "{{count}} restants", True),
    ('Read <a href="/en">terms</a>', 'Lire <a href="/fr">conditions</a>', True),
    ("Read <b>this</b>", "Lire ceci", False),
    ("Hi %{name}", "Bonjour %{name}", True),
    ("Hi %{name}", "Bonjour {name}", False),
    ("{percent}% off", "{percent} % de réduction", True),
])
def test_placeholder_rules(source, translation, same):
    assert (placeholders(source) == placeholders(translation)) is same


@pytest.mark.parametrize("source, code, target", [
    ("locales/en.json", "fr", "locales/fr.json"),
    ("locales/en/common.json", "pt-BR", "locales/pt-BR/common.json"),
    ("messages/en-US.json", "de", "messages/de.json"),
    ("res/en_US/a.json", "pt-BR", "res/pt_BR/a.json"),
    ("en-docs/en.json", "de", "en-docs/de.json"),
])
def test_where_files_are_saved(source, code, target):
    from pathlib import Path
    assert target_path(Path(source), "en", code, None) == Path(target)


def test_unclear_destination_asks_for_out(app):
    app.write("strings.json", {"a": "One"})
    with pytest.raises(LocalizeError, match="--out"):
        localize_file(FakeNativ(), "strings.json", "fr")
    localize_file(FakeNativ(), "strings.json", "fr", out="i18n/{lang}/{name}")
    assert app.read("i18n/fr/strings.json") == {"a": "[One]"}


def test_the_command(app, capsys):
    app.write("locales/en.json", {"a": "One", "b": "Two {x}"})
    assert main(["localize", "locales/en.json", "--to", "fr,German", "--dry-run"]) == 0
    assert "locales/de.json: 2 to translate" in capsys.readouterr().out
    assert not (app.root / "locales/fr.json").exists()
    with patch("nativ._cli._get_client", return_value=FakeNativ({"Two {x}": "Deux"})):
        assert main(["localize", "locales/en.json", "--to", "fr,de", "--json"]) == 1
    shown = capsys.readouterr()
    report = json.loads(shown.out)
    assert [item["language"] for item in report] == ["fr", "de"]
    assert report[0]["left_out"][0]["key"] == "b" and "try again" in shown.err
    assert app.read("locales/de.json") == {"a": "[One]"}


def test_mistakes_are_explained_before_anything_is_paid_for(app, capsys):
    app.write("locales/en.json", {"a": "One"})
    client = FakeNativ()
    with patch("nativ._cli._get_client", return_value=client):
        assert main(["localize", "locales/en.json", "--to", "fr,klingon"]) == 1
        assert main(["localize", "locales/fr.yaml", "--to", "fr"]) == 1
        assert main(["localize", "locales/none.json", "--to", "fr"]) == 1
    errors = capsys.readouterr().err
    assert "klingon" in errors and "GitHub Action" in errors and "no file" in errors
    assert client.calls == []


def test_running_out_of_credits_is_explained(app, capsys):
    app.write("locales/en.json", {"a": "One"})
    with patch("nativ._cli._get_client", return_value=FakeNativ(fail_after=0)):
        assert main(["localize", "locales/en.json", "--to", "fr"]) == 1
    assert "Add credits" in capsys.readouterr().err
    assert not (app.root / "locales/fr.json").exists()
