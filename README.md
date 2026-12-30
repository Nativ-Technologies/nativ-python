# Nativ Python SDK

Localize text, app strings, images, video and subtitles in your brand's voice, from Python or the command line. This is the official client for [Nativ](https://www.usenativ.com), an AI localization platform.

Every translation uses your workspace's translation memory, glossary, style guides and brand voice.

## Installation

```bash
pip install nativ
```

Create an API key in the [Nativ dashboard](https://dashboard.usenativ.com/settings?tab=api-keys), under Settings, API Keys. Put it in `NATIV_API_KEY`.

## Localize an app

```bash
nativ localize locales/en.json --to fr,de,ja
# locales/fr.json: 42 translated, 0 kept
# locales/de.json: 42 translated, 0 kept
# locales/ja.json: 42 translated, 0 kept
```

This reads JSON locale files (nested or flat keys), Flutter ARB files and Chrome extension messages. It works without installing too: `uvx nativ localize ...`.

- **Only missing strings are translated.** Run it again after adding strings and you pay for the new ones alone. Existing translations, key order and extra keys stay as they are.
- **Placeholders are checked.** A translation that loses `{name}`, `{{count}}`, `%s`, a tag or an ICU plural is left out and reported, because it could break the app. Run the command again to retry it.
- **Related strings go together**, up to 500 in one paid request, so terms stay consistent. The key of each string goes along, because "Open" can be a button or a state.
- **`--dry-run`** shows what would be translated. It needs no API key and costs nothing.

Add `--context "Banking app for teenagers"` to say what the app is, `--out "i18n/{lang}/{name}"` to choose where files go, and `--json` for a report that scripts and AI agents can read. For YAML and PO files, use the [GitHub Action](https://github.com/Nativ-Technologies/nativ-github-action).

If your library uses key suffixes for plurals (`item_one`, `item_other`), they are translated as they are. Add `_few` and `_many` yourself for languages that need them.

## Quick start

```python
from nativ import Nativ

client = Nativ(api_key="nativ_...")  # or set NATIV_API_KEY env var

# Translate text
result = client.translate("Launch your product globally", target_language="French")
print(result.translated_text)  # "Lancez votre produit à l'international"
print(result.tm_match)         # TM match details (score, source, etc.)

# Translate related strings together
results = client.translate_batch(
    ["Sign up", "Log in", "Settings"],
    target_language="German",
    context="Buttons in a mobile app",
    shared_context=True,
)
for r in results:
    print(r.translated_text)
```

`shared_context=True` sends up to 500 texts in one request. Terms stay consistent, it is faster, and it costs less: together they cost as much as one text, 10 credits a word for the first 100 words, then 1 a word, and at least 100. Without it, each text is a request of its own. `glossary` and `max_characters` (for example 30 for ad headlines) apply to every text in the list.

Short texts can mean several things. `context_list` says what each one is, in the same order, for example `context_list=["signup.button", "login.button", "menu.settings"]`.

## CLI

The `nativ` command is included when you install the SDK. Set your API key once and use it from any terminal or CI pipeline.

```bash
export NATIV_API_KEY="nativ_..."
```

### Translate

```bash
nativ translate "Launch your product globally" --to French
# Lancez votre produit à l'international

nativ t "Hello" --to German --formality formal --backtranslate --json
```

### Batch translate

```bash
nativ batch "Sign up" "Log in" "Settings" --to Spanish

# Or pipe from stdin (one text per line):
cat strings.txt | nativ batch --to Japanese
```

### Translation memory

```bash
nativ tm search "Hello" --target-lang fr
nativ tm list --target-lang fr --limit 10
nativ tm add "Hello" "Bonjour" --source-lang en --target-lang fr
nativ tm stats
nativ tm delete <entry-id>
```

### Languages, style guides, brand voice

```bash
nativ languages
nativ style-guides
nativ brand-voice
```

### OCR & image inspection

```bash
nativ extract screenshot.png
nativ inspect ad_creative.jpg --countries "Japan,Brazil"
nativ transcribe clip.mp4 --keep-bed
nativ voices --language-code fr
nativ subtitle-parse captions.srt
```

### JSON output

Every command supports `--json` for machine-readable output, perfect for shell scripts and CI:

```bash
nativ translate "Hello" --to French --json | jq .translated_text
```

## Async usage

```python
import asyncio
from nativ import AsyncNativ

async def main():
    async with AsyncNativ() as client:
        result = await client.translate("Hello", target_language="Japanese")
        print(result.translated_text)

asyncio.run(main())
```

## Features

### Translation

```python
result = client.translate(
    "Welcome to our platform",
    target_language="Spanish",
    context="SaaS onboarding email subject line",
    formality="formal",
    backtranslate=True,
)

print(result.translated_text)   # translated text
print(result.backtranslation)   # back-translation for QA
print(result.rationale)         # AI explanation of translation choices
print(result.tm_match.score)    # TM match percentage
```

### OCR — extract text from images

```python
result = client.extract_text("screenshot.png")
print(result.extracted_text)
```

### Translate the words in an image

Read the words, translate them, and put them back in place. The rest of the design stays as it is.

```python
words = client.extract_text_segments("banner_en.png")
lines = client.translate_batch(words, "French", context="Words on a summer sale banner", shared_context=True)

result = client.localize_image(
    "banner_en.png",
    [(word, line.translated_text) for word, line in zip(words, lines)],
    language_code="fr-FR",
)
result.images[0].save("banner_fr.png")
```

Check `lines` before you make the image. The result is a flat image, not editable layers.

### Styled text from a reference image

`culturalize_image` draws one short text in the style of a reference image.

```python
result = client.culturalize_image(
    "banner_en.png",
    text="Soldes d'été",
    language_code="fr",
    num_images=3,
)
for img in result.images:
    # img.image_base64 contains the generated image
    pass
```

### Cultural sensitivity inspection

```python
result = client.inspect_image("ad_creative.jpg")
print(result.verdict)  # "SAFE" or "NOT SAFE"
for issue in result.affected_countries:
    print(f"{issue.country}: {issue.issue} → {issue.suggestion}")
```

### Audio, video, and subtitles

```python
# Speech-to-text (audio or video). Draft is unbilled; synthesize is billed.
draft = client.transcribe_audio("clip.mp4", keep_background_music=True)

voices = client.list_voices(language_code="fr")
dub = client.synthesize_audio(
    language="French",
    language_code="fr",
    voice_id=voices.voices[0].id,
    segments=[{"text": s.text, "start_ms": s.start_ms, "end_ms": s.end_ms} for s in draft.segments],
    video_id=draft.video_id,
    source_duration_ms=draft.duration_ms,
    stem_id=draft.stem_id,
    keep_background_music=True,
)
# dub.audio_base64 / dub.video_base64

cues = client.parse_subtitle("captions.srt")
localized = client.localize_subtitles(["fr", "de"], subtitle="captions.srt")
print(localized.languages[0].srt_utf8)
```

### Translation memory

```python
# Search
matches = client.search_tm("Sign up", target_language_code="fr")
for m in matches:
    print(f"{m.score:.0f}% — {m.source_text} → {m.target_text}")

# Add entry
client.add_tm_entry(
    source_text="Sign up",
    target_text="S'inscrire",
    source_language_code="en",
    target_language_code="fr-FR",
    name="onboarding CTA",
)

# List & filter
entries = client.list_tm_entries(target_language_code="fr-FR", enabled_only=True)
print(f"{entries.total} entries")

# Stats
stats = client.get_tm_stats()
print(f"{stats.total} total, {stats.enabled} enabled")
```

### Languages

```python
languages = client.get_languages()
for lang in languages:
    print(f"{lang.language} ({lang.language_code}) — formality: {lang.formality}")
```

### Style guides & brand voice

```python
# List style guides
guides = client.get_style_guides()
for g in guides:
    print(f"{g.title} — {'enabled' if g.is_enabled else 'disabled'}")

# Get brand voice prompt
voice = client.get_brand_voice()
print(voice.prompt)

# Create a style guide
client.create_style_guide(
    title="Tone of Voice",
    content="Always use active voice. Avoid jargon.",
)
```

## Error handling

Every error says what happened, and `error.hint` says what to do next. Python 3.11 and newer print both.

```python
from nativ import Nativ, InsufficientCreditsError, AuthenticationError

client = Nativ()

try:
    result = client.translate("Hello", target_language="French")
except (AuthenticationError, InsufficientCreditsError) as error:
    print(error, error.hint)
```

All exceptions inherit from `NativError` and carry `hint`, `status_code` and `body`.

| Exception                  | HTTP | When                          |
|----------------------------|------|-------------------------------|
| `AuthenticationError`      | 401  | Invalid or missing API key    |
| `InsufficientCreditsError` | 402  | Not enough credits            |
| `ValidationError`          | 400, 422 | Bad request parameters    |
| `NotFoundError`            | 404  | Resource not found            |
| `RateLimitError`           | 429  | Too many requests             |
| `ServerError`              | 5xx  | Nativ API server error        |

## Configuration

```python
client = Nativ(
    api_key="nativ_...",          # or NATIV_API_KEY env var
    base_url="https://...",       # or NATIV_API_URL env var (default: api.usenativ.com)
    timeout=120.0,                # request timeout in seconds
)
```

## For AI agents

- **[Nativ MCP server](https://www.usenativ.com/integrations/mcp/)**: use Nativ from Claude, ChatGPT, Grok Build and other AI apps.
- **[langchain-nativ](https://pypi.org/project/langchain-nativ/)**: tools for LangChain agents.
- **[llamaindex-nativ](https://pypi.org/project/llamaindex-nativ/)**: tools for LlamaIndex agents.
- **[CrewAI](https://github.com/Nativ-Technologies/nativ-docs/blob/main/crewai/SETUP.md)**: wrap this SDK as CrewAI tools.
- **[Coding agents](https://www.usenativ.com/integrations/coding-agents/)**: set up Claude Code, Codex, Grok Build (formerly Cursor), VS Code, Antigravity and more.

## License

MIT
