# Year of the Game: rendered speech

Spoken audio for the game's **text cards** (quotes, poems and other text read aloud instead of a
YouTube clip). The texts live in the game repo (`CloudFort-xyz/year-of-the-game`, `packs/<id>/pack.json`);
this repo holds only what `render.bat` makes from them:

- `packs/<pack>/<card>.mp3`: mono, 48 kbit/s, silence trimmed, loudness evened out.
- `packs/<pack>/manifest.json`: per card the `textHash` (what the game build checks), the voice,
  engine, licence and length.
- `refs/<name>.wav`: reference clips that cloning voices copy. Made once, then kept, so the voice
  never drifts between runs.

The repo is public on purpose: the game build downloads it, and the same audio is served in the
game's pack zips anyway.

## Render (Windows)

Needs git signed in to GitHub (to push) and, for the English voice, an NVIDIA card (RTX 20xx or newer
is best; a GTX 10xx works too). Clone this repo once, then double-click `render.bat`. Each run:

1. updates this repo, so the tool keeps itself current (and restarts if the script changed);
2. fetches uv and ffmpeg into `.tools\` if they aren't installed, and gets the latest game repo
   into `.work\`;
3. renders only text cards that are new or whose spoken text, voice or settings changed, and deletes
   audio of cards that are gone;
4. commits and pushes to `main` here. The game's next build picks the audio up.

The first run also sets up each engine's Python environment in `.venvs\` and downloads its model into
`.cache\` (Chatterbox: about 6 GB together). Nothing is installed system-wide; delete the folder to
remove everything.

Options (`render.bat -DryRun`, combine as needed):

| Option | Does |
|---|---|
| `-DryRun` | Only list what would be rendered or removed. |
| `-Pack hungarian-quotes,poems` | Only these packs. |
| `-Limit 10` | Render at most 10 clips (a quick try). |
| `-Force` | Render everything again. |
| `-Cpu` | Don't use the graphics card (slow for Chatterbox). |
| `-Reinstall` | Rebuild the Python environments (e.g. after moving to another PC). |
| `-NoPush` | Commit but don't push. |
| `-Game C:\path\to\year-of-the-game` | Use your own game repo checkout instead of `.work\` (to hear quotes before they're merged). |

Linux/macOS: `./render.sh` with the same options in `--long-form` (`--dry-run`, `--pack x`); needs
git, uv and ffmpeg on the PATH.

## Text cards (in the game repo)

A card with a `text` field is a text card. Its spoken text is `speak` if given (for pronunciation,
e.g. years written out), else `text`. Its language is the card's `lang`, else the pack's `language`.

```json
{"id": "q001", "year": 1846, "title": "Szeptember végén", "artist": "Petőfi Sándor",
 "text": "Még nyílnak a völgyben a kerti virágok…", "media": {"file": "media/q001.mp3"}}
```

`textHash` = the first 16 hex digits of SHA-256 of `<lang>\n<spoken text>` (UTF-8, both trimmed).
The game build includes a clip only when its manifest `textHash` matches the card, so an edited
quote never plays old audio; it's left out until the next render.

## Voices

`render/voices.json` picks the voice per language (`default`), optionally per pack (`packs`), and
lists every voice with its engine and licence. Engines are in `render/engines.json` plus one
`render/engines/<name>_engine.py` each (`load` + `synth`); adding an engine means adding those two.

| Voice | Engine | Language | Licence |
|---|---|---|---|
| `cori-chatterbox` (English default) | Chatterbox cloning `refs/cori.wav` | en | Chatterbox MIT (adds an inaudible watermark); reference made with Piper cori (public domain) |
| `cori`, `libritts-r` | Piper | en | public domain; CC BY 4.0 (needs a credit) |
| `anna` (Hungarian default for now), `berta`, `imre` | Piper | hu | CC0 |
| `espeak-en`, `espeak-hu` | eSpeak NG | en, hu | testing only |

The Hungarian default is a stand-in until the natural Hungarian engines (OmniVoice, MOSS-TTS, XTTS,
F5-TTS) have been compared. Changing a voice re-renders every clip that uses it on the next run.
