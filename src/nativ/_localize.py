"""Translate an app's locale files. This is what ``nativ localize`` runs.

Reads JSON locale files (nested or flat keys), Flutter ARB files and Chrome
extension messages. Only strings missing from the target file are translated, so
running it again after adding a few strings pays for those strings alone.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple, Union

from ._client import _shared_requests

Key = Tuple[Union[str, int], ...]

_LANGUAGES = dict(
    pair.split(":") for pair in (
        "af:Afrikaans|am:Amharic|ar:Arabic|as:Assamese|az:Azerbaijani|be:Belarusian|"
        "bg:Bulgarian|bn:Bengali|bs:Bosnian|ca:Catalan|cs:Czech|cy:Welsh|da:Danish|"
        "de:German|el:Greek|en:English|es:Spanish|et:Estonian|eu:Basque|fa:Persian|"
        "fi:Finnish|fil:Filipino|fr:French|ga:Irish|gl:Galician|gu:Gujarati|ha:Hausa|"
        "he:Hebrew|hi:Hindi|hr:Croatian|hu:Hungarian|hy:Armenian|id:Indonesian|"
        "ig:Igbo|is:Icelandic|it:Italian|ja:Japanese|jv:Javanese|ka:Georgian|"
        "kk:Kazakh|km:Khmer|kn:Kannada|ko:Korean|ky:Kyrgyz|lo:Lao|lt:Lithuanian|"
        "lv:Latvian|mk:Macedonian|ml:Malayalam|mn:Mongolian|mr:Marathi|ms:Malay|"
        "mt:Maltese|my:Burmese|nb:Norwegian Bokmål|ne:Nepali|nl:Dutch|"
        "nn:Norwegian Nynorsk|no:Norwegian|or:Odia|pa:Punjabi|pl:Polish|ps:Pashto|"
        "pt:Portuguese|ro:Romanian|ru:Russian|sd:Sindhi|si:Sinhala|sk:Slovak|"
        "sl:Slovenian|so:Somali|sq:Albanian|sr:Serbian|sv:Swedish|sw:Swahili|"
        "ta:Tamil|te:Telugu|th:Thai|tl:Tagalog|tr:Turkish|uk:Ukrainian|ur:Urdu|"
        "uz:Uzbek|vi:Vietnamese|xh:Xhosa|yo:Yoruba|zh:Chinese|zu:Zulu"
    ).split("|")
)
_REGIONS = dict(
    pair.split(":") for pair in (
        "AE:United Arab Emirates|AR:Argentina|AT:Austria|AU:Australia|BE:Belgium|"
        "BR:Brazil|CA:Canada|CH:Switzerland|CL:Chile|CN:Simplified|CO:Colombia|"
        "DE:Germany|EG:Egypt|ES:Spain|FR:France|GB:United Kingdom|HK:Hong Kong|"
        "HANS:Simplified|HANT:Traditional|IE:Ireland|IN:India|IT:Italy|MX:Mexico|"
        "NL:Netherlands|NZ:New Zealand|PE:Peru|PT:Portugal|SA:Saudi Arabia|"
        "SG:Singapore|TW:Traditional, Taiwan|US:United States|419:Latin America"
    ).split("|")
)


class LocalizeError(ValueError):
    """The files or options cannot be used. The message says how to fix it."""


@dataclass
class FileResult:
    """What happened to one target file."""

    source: str
    file: str
    language: str
    translated: int = 0
    kept: int = 0
    copied: int = 0
    requests: int = 0
    left_out: List[Dict[str, str]] = field(default_factory=list)


def language_code(language: str) -> str:
    """Accept ``fr`` or ``French``, and return the code."""
    names = {name.lower(): code for code, name in _LANGUAGES.items()}
    return names.get(language.strip().lower(), language.strip())


def language_name(code: str) -> str:
    """``pt-BR`` becomes ``Portuguese (Brazil)``."""
    base, *rest = re.split(r"[-_]", code)
    name = _LANGUAGES.get(base.lower())
    if not name:
        raise LocalizeError(
            f"'{code}' is not a language code this command knows. Use codes such as "
            "fr, de, ja or pt-BR."
        )
    if not rest:
        return name
    return f"{name} ({', '.join(_REGIONS.get(part.upper(), part) for part in rest)})"


# ---------------------------------------------------------------------------
# Placeholders
# ---------------------------------------------------------------------------

_CODE = re.compile(
    r"(?P<double>\{\{[^{}]*\}\})"
    r"|(?P<other>[$%]\{[^{}]*\}|\$t\([^)]*\)|\$[A-Za-z0-9_@]+\$|%\([A-Za-z_]\w*\)[sdif]"
    r"|%(?:\d+\$)?[-+0#]*\d*(?:\.\d+)?(?:hh|ll|[hlLqjzt])?[sdiufFeEgGxXoc@])"
    r"|(?P<tag></?[A-Za-z][\w.-]*)(?:\s[^<>]*)?/?>"
)
_BRANCHES = re.compile(r"\s*(plural|selectordinal|select)\s*,")


def _arguments(text: str) -> Set[str]:
    """Names of ``{arguments}``, including those inside ICU plural branches."""
    found: Set[str] = set()

    def message(at: int, inside: bool) -> int:
        while at < len(text):
            if text[at] == "{":
                at = argument(at + 1)
            elif text[at] == "}" and inside:
                return at + 1
            else:
                at += 1
        return at

    def argument(at: int) -> int:
        end = re.compile(r"[,{}]").search(text, at)
        if not end or end.group() == "{":
            return end.start() if end else len(text)
        name = text[at:end.start()].strip()
        if end.group() == "}":
            found.add("{%s}" % name)
            return end.end()
        kind = _BRANCHES.match(text, end.end())
        if not kind:
            close = text.find("}", end.end())
            found.add("{%s}" % name)
            return close + 1 if close >= 0 else len(text)
        found.add("{%s, %s}" % (name, kind.group(1)))
        at = kind.end()
        while at < len(text) and text[at] != "}":
            at = message(at + 1, True) if text[at] == "{" else at + 1
        return at + 1

    message(0, False)
    return found


def placeholders(text: str) -> "Counter[str]":
    """Everything in a string that code reads: ``{name}``, ``%{name}``, ``%s``, ``<b>``."""
    found: "Counter[str]" = Counter()
    for match in _CODE.finditer(text):
        if match.group("double"):
            found[re.sub(r"\s", "", match.group("double"))] = 1
        elif match.group("other"):
            found[match.group("other")] += 1
        else:
            found[match.group("tag") + ">"] = 1
    for name in _arguments(_CODE.sub("", text)):
        found[name] = 1
    return found


def _problem(source: str, translation: str) -> Optional[str]:
    before, after = placeholders(source), placeholders(translation)
    if before == after:
        return None
    lost, added = sorted(before - after), sorted(after - before)
    parts = []
    if lost:
        parts.append(f"the translation lost {', '.join(lost)}")
    if added:
        parts.append(f"the translation added {', '.join(added)}")
    return " and ".join(parts)


def _has_words(text: str) -> bool:
    text = re.sub(r"https?://\S+|\S+@\S+\.\S+", "", text)
    return any(char.isalpha() for char in _CODE.sub("", re.sub(r"\{\w*\}", "", text)))


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def _is_chrome(path: Path) -> bool:
    return "_locales" in path.parts and path.name == "messages.json"


def _strings(node: Any, path: Path, key: Key = ()) -> Iterator[Tuple[Key, str]]:
    """Every string to translate, with its key, in file order."""
    if isinstance(node, str):
        if not _is_chrome(path) or (len(key) == 2 and key[1] == "message"):
            yield key, node
    elif isinstance(node, dict):
        for name, value in node.items():
            if path.suffix == ".arb" and name.startswith("@"):
                continue
            yield from _strings(value, path, key + (name,))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _strings(value, path, key + (index,))


def _at(node: Any, key: Key) -> Any:
    for part in key:
        try:
            node = node[part]
        except (KeyError, IndexError, TypeError):
            return None
    return node


_LEFT_OUT = object()


def _build(source: Any, existing: Any, done: Dict[Key, str], ours: Set[Key],
           key: Key = ()) -> Any:
    """The target file: the source's order, plus any extra keys already there."""
    if isinstance(source, dict):
        old = existing if isinstance(existing, dict) else {}
        built = {}
        for name, value in source.items():
            item = _build(value, old.get(name), done, ours, key + (name,))
            if item is not _LEFT_OUT:
                built[name] = item
        for name, value in old.items():
            if name not in source:
                built[name] = value
        return built
    if isinstance(source, list):
        before = existing if isinstance(existing, list) else []
        items = [
            _build(value, before[index] if index < len(before) else None, done, ours, key + (index,))
            for index, value in enumerate(source)
        ]
        # A list cannot have a gap, so a string left out stays in the source language.
        return [value if item is _LEFT_OUT else item for item, value in zip(items, source)]
    if key in ours:
        return done.get(key, _LEFT_OUT)
    return existing if existing is not None else source


def _dotted(key: Key) -> str:
    return ".".join(str(part) for part in key)


def target_path(source: Path, source_code: str, code: str, out: Optional[str]) -> Path:
    """Where to save a language: ``locales/en.json`` becomes ``locales/fr.json``."""
    underscore = source.suffix == ".arb" or _is_chrome(source)
    if out:
        if "{lang}" not in out:
            raise LocalizeError("--out needs {lang} in it, for example 'locales/{lang}.json'.")
        written = code.replace("-", "_") if underscore else code
        return Path(out.replace("{lang}", written).replace("{name}", source.name))
    base = re.escape(re.split(r"[-_]", source_code)[0])
    found = list(re.finditer(
        rf"(?<![A-Za-z0-9]){base}(?:[-_](?:[A-Z]{{2}}|[A-Z][a-z]{{3}}|us|gb))?(?![A-Za-z0-9])",
        str(source),
    ))
    if not found:
        raise LocalizeError(
            f"Can't tell where to save the other languages, because '{source}' has no "
            f"'{source_code}' in its path. Say where with --out, for example "
            "--out 'locales/{lang}.json'."
        )
    last = found[-1]
    if underscore or "_" in last.group():
        code = code.replace("-", "_")
    return Path(str(source)[:last.start()] + code + str(source)[last.end():])


def _read(path: Path) -> Any:
    if path.suffix not in (".json", ".arb"):
        raise LocalizeError(
            f"'{path}' is not a JSON or ARB file. For YAML and PO files, use the Nativ "
            "GitHub Action: https://github.com/Nativ-Technologies/nativ-github-action"
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise LocalizeError(f"There is no file at '{path}'.") from None
    except ValueError as error:
        raise LocalizeError(f"'{path}' is not valid JSON: {error}") from None
    if not isinstance(data, (dict, list)):
        raise LocalizeError(f"'{path}' has no keys to translate.")
    return data


def _indent(text: str) -> Union[int, str]:
    found = re.search(r"\n([ \t]+)\S", text)
    if not found:
        return 2
    return "\t" if "\t" in found.group(1) else len(found.group(1))


# ---------------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------------


def localize_file(
    client: Any,
    source: Union[str, Path],
    code: str,
    *,
    source_code: str = "en",
    out: Optional[str] = None,
    context: Optional[str] = None,
    formality: Optional[str] = None,
    force: bool = False,
    dry_run: bool = False,
) -> FileResult:
    """Translate one locale file into one language and save it.

    A translation that lost or invented a placeholder is left out instead of
    saved, because it could break the app. Apps show the source language for a
    missing string, and running the command again tries it again.
    """
    source = Path(source)
    data = _read(source)
    target = target_path(source, source_code, code, out)
    if target == source:
        raise LocalizeError(f"'{code}' is the language of '{source}' itself.")
    existing = _read(target) if target.exists() else None
    result = FileResult(str(source), str(target), code)

    done: Dict[Key, str] = {}
    todo: List[Tuple[Key, str]] = []
    found = list(_strings(data, source))
    for key, text in found:
        old = _at(existing, key)
        if isinstance(old, str) and old.strip() and not force:
            done[key] = old
            result.kept += 1
        elif not _has_words(text):
            done[key] = text
            result.copied += 1
        else:
            todo.append((key, text))

    groups = _shared_requests([text for _, text in todo])
    result.requests = len(groups)
    if dry_run:
        result.translated = len(todo)
        return result

    def save() -> None:
        built = _build(data, existing, done, {key for key, _ in found})
        if source.suffix == ".arb":
            # Descriptions belong in the source file only.
            old = existing if isinstance(existing, dict) else {}
            built = {
                "@@locale": code.replace("-", "_"),
                **{name: value for name, value in built.items()
                   if name != "@@locale" and (not name.startswith("@") or name in old)},
            }
        if built == existing:
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        indent = _indent(source.read_text(encoding="utf-8-sig"))
        target.write_text(
            json.dumps(built, ensure_ascii=False, indent=indent) + "\n", encoding="utf-8"
        )

    waiting = iter(todo)
    finished = False
    try:
        for group in groups:
            keys = [next(waiting) for _ in group]
            translations = client.translate_batch(
                group, language_name(code),
                target_language_code=code,
                source_language=language_name(source_code),
                source_language_code=source_code,
                context=_context(context, [key for key, _ in keys]),
                formality=formality,
                shared_context=True,
            )
            for (key, text), translation in zip(keys, translations):
                problem = _problem(text, translation.translated_text)
                if problem:
                    result.left_out.append({"key": _dotted(key), "reason": problem})
                else:
                    done[key] = translation.translated_text
                    result.translated += 1
        finished = True
    finally:
        # Keep work that is already paid for, even if a later request failed.
        if finished or result.translated:
            save()
    return result


def _context(context: Optional[str], keys: Sequence[Key]) -> str:
    parts = [context.strip()] if context and context.strip() else []
    parts.append(
        "These are interface strings from an app's locale file. Keep placeholders such "
        "as {name}, %{name}, {{count}} and %s, HTML tags and ICU plural syntax exactly "
        "as they are. Their keys, in the same order: " + ", ".join(_dotted(key) for key in keys)
    )
    return "\n".join(parts)
