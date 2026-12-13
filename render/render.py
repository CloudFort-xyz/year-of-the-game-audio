#!/usr/bin/env python3
"""Renders the game's text cards into speech: packs/<pack>/<card>.mp3 plus packs/<pack>/manifest.json.

Reads every pack.json in the game repo (CloudFort-xyz/year-of-the-game, packs/<id>/pack.json). A card
with a "text" field is a text card: its spoken text is "speak" if given, else "text", in the card's
"lang" or else the pack's "language". voices.json picks the voice per language (and per pack).
Only cards whose spoken text, voice or engine settings changed since the last run are rendered;
audio of cards that are gone is deleted. Then the changes are committed and pushed to this repo.

Standard library only: engines run in their own virtual environments (render/worker.py), made with uv.
Run it through render.bat (Windows) or render.sh, which also update this repo first.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RENDER = ROOT / 'render'
PACKS = ROOT / 'packs'
REFS = ROOT / 'refs'
VENVS = ROOT / '.venvs'
CACHE = ROOT / '.cache'
WORK = ROOT / '.work'
GAME_REPO = 'https://github.com/CloudFort-xyz/year-of-the-game.git'
WINDOWS = platform.system() == 'Windows'
# Bump when the mp3 conversion changes, so every clip is made again.
ENCODE_VERSION = 1


def say(text: str = '', color: str = '') -> None:
    codes = {'red': '31', 'green': '32', 'yellow': '33', 'cyan': '36', 'grey': '90'}
    if color and sys.stdout.isatty():
        text = f'\033[{codes[color]}m{text}\033[0m'
    print(text, flush=True)


def fail(text: str) -> None:
    say(text, 'red')
    sys.exit(1)


def sha(data: str | bytes) -> str:
    return hashlib.sha256(data.encode('utf-8') if isinstance(data, str) else data).hexdigest()


def text_hash(lang: str, spoken: str) -> str:
    """The game's build computes the same value to tell whether a clip still matches its card."""
    return sha(f'{lang}\n{spoken}')[:16]


def load_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding='utf-8'))


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


# ---------------------------------------------------------------- game repo

def game_checkout(path: str | None, update: bool) -> Path:
    if path:
        p = Path(path).resolve()
        if not (p / 'packs').is_dir():
            fail(f'{p} has no packs/ folder: is it the game repo?')
        return p
    p = WORK / 'year-of-the-game'
    if not (p / '.git').is_dir():
        say('Getting the game repo (quotes)...', 'cyan')
        WORK.mkdir(parents=True, exist_ok=True)
        run(['git', 'clone', '--depth', '1', '--branch', 'main', GAME_REPO, p])
    elif update:
        say('Updating the game repo (quotes)...', 'cyan')
        run(['git', '-C', p, 'fetch', '--depth', '1', 'origin', 'main'])
        run(['git', '-C', p, 'reset', '--hard', '--quiet', 'FETCH_HEAD'])
    return p


def text_cards(game: Path, only: set[str]) -> dict[str, list[dict]]:
    """Pack id -> its text cards, each {id, lang, text, spoken}."""
    out: dict[str, list[dict]] = {}
    for pj in sorted((game / 'packs').glob('*/pack.json')):
        try:
            pack = json.loads(pj.read_text(encoding='utf-8'))
        except json.JSONDecodeError as e:
            say(f'  skipped {pj.parent.name}: pack.json is not valid JSON ({e})', 'yellow')
            continue
        pid = pack.get('id', pj.parent.name)
        if only and pid not in only:
            continue
        cards = []
        for c in pack.get('cards', []):
            text = c.get('text')
            if not isinstance(text, str) or not text.strip():
                continue
            lang = (c.get('lang') or pack.get('language') or 'en').strip()
            spoken = (c.get('speak') or text).strip()
            cards.append({'id': c['id'], 'lang': lang, 'text': text.strip(), 'spoken': spoken})
        if cards:
            out[pid] = cards
    return out


# ---------------------------------------------------------------- voices and engines

def pick_voice(voices: dict, pack: str, lang: str) -> str | None:
    base = lang.split('-')[0].lower()
    for table in (voices.get('packs', {}).get(pack, {}), voices.get('default', {})):
        for key in (lang, base):
            if key in table:
                return table[key]
    return None


def gpu() -> dict:
    """Name, VRAM in GB and compute capability of the first NVIDIA card, or {} without one."""
    exe = shutil.which('nvidia-smi')
    if not exe:
        return {}
    try:
        out = subprocess.run([exe, '--query-gpu=name,memory.total,compute_cap', '--format=csv,noheader,nounits'],
                             capture_output=True, text=True, timeout=20).stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return {}
    if not out:
        return {}
    parts = [x.strip() for x in out[0].split(',')]
    info = {'name': parts[0]}
    try:
        info['vram'] = round(int(parts[1]) / 1024, 1)
    except (IndexError, ValueError):
        pass
    try:
        info['cap'] = float(parts[2])
    except (IndexError, ValueError):
        pass
    return info


def torch_plan(card: dict, cpu: bool) -> tuple[str, list[str]]:
    """PyTorch wheel index and pins for this machine. Chatterbox pins torch 2.6, which has no RTX 50 kernels
    and still has them for older cards (GTX 10xx); RTX 50 cards (compute capability 12) need 2.8 with CUDA 12.8."""
    if cpu or not card:
        return 'https://download.pytorch.org/whl/cpu', ['torch==2.6.0', 'torchaudio==2.6.0']
    if card.get('cap', 0) >= 12:
        return 'https://download.pytorch.org/whl/cu128', ['torch==2.8.0', 'torchaudio==2.8.0']
    return 'https://download.pytorch.org/whl/cu124', ['torch==2.6.0', 'torchaudio==2.6.0']


def venv_python(group: str) -> Path:
    return VENVS / group / ('Scripts/python.exe' if WINDOWS else 'bin/python')


def ensure_venv(group: str, spec: dict, card: dict, cpu: bool, reinstall: bool) -> Path:
    """One virtual environment per engine group, rebuilt when its requirements change."""
    if not spec.get('requires'):
        return Path(sys.executable)
    uv = shutil.which('uv')
    if not uv:
        fail('uv was not found: run render.bat (Windows) or render.sh, which set it up.')
    index, pins = torch_plan(card, cpu) if spec.get('torch') else ('', [])
    wanted = sha(json.dumps([spec['requires'], index, pins, spec.get('python', '3.12')]))
    py = venv_python(group)
    marker = VENVS / group / '.installed'
    if not reinstall and py.exists() and marker.exists() and marker.read_text().strip() == wanted:
        return py
    say(f'Setting up {group} (first run or new requirements; this can take a while)...', 'cyan')
    if (VENVS / group).exists():
        shutil.rmtree(VENVS / group)
    run([uv, 'venv', '--quiet', '--python', spec.get('python', '3.12'), VENVS / group])
    cmd = [uv, 'pip', 'install', '--python', py]
    if pins:
        say(f'  PyTorch: {" ".join(pins)} from {index.rsplit("/", 1)[-1]}'
            + (' (no NVIDIA card or -Cpu)' if index.endswith('cpu') else f' for {card.get("name", "this card")}'), 'grey')
        overrides = VENVS / f'{group}-overrides.txt'
        overrides.write_text('\n'.join(pins) + '\n')
        cmd += ['--extra-index-url', index, '--index-strategy', 'unsafe-best-match', '--override', overrides, *pins]
    run(cmd + spec['requires'])
    check = spec.get('check')
    if check:
        r = subprocess.run([py, '-c', check], capture_output=True, text=True)
        if r.returncode:
            fail(f'{group}: the packages installed but importing them failed:\n{r.stderr.strip()[-2000:]}')
    marker.write_text(wanted)
    return py


# ---------------------------------------------------------------- references

def ensure_ref(name: str, voices: dict, engines: dict, card: dict, args) -> Path:
    """A reference voice clip for cloning engines: refs/<name>.wav, committed so it never changes by itself."""
    wav = REFS / f'{name}.wav'
    if wav.exists():
        return wav
    ref = voices.get('refs', {}).get(name)
    if not ref or 'make' not in ref:
        fail(f'refs/{name}.wav is missing and voices.json says nothing about how to make it.')
    make = ref['make']
    say(f'Making reference clip refs/{name}.wav with {make["voice"]}...', 'cyan')
    vcfg = voices['voices'][make['voice']]
    engine = vcfg['engine']
    py = ensure_venv(engines[engine]['group'], engines[engine], card, args.cpu, False)
    with tempfile.TemporaryDirectory() as tmp:
        jobs = {'engine': engine, 'voice': vcfg, 'cache': str(CACHE), 'jobs': [{'text': ref['text'], 'lang': ref['lang'], 'out': str(wav)}]}
        jf = Path(tmp) / 'jobs.json'
        save_json(jf, jobs)
        REFS.mkdir(exist_ok=True)
        run([py, RENDER / 'worker.py', jf])
    return wav


# ---------------------------------------------------------------- encoding

def ffmpeg() -> str:
    exe = shutil.which('ffmpeg')
    if not exe:
        fail('ffmpeg was not found: run render.bat (Windows) or render.sh, which set it up.')
    return exe


def to_mp3(wav: Path, mp3: Path) -> float:
    """Trims silence at both ends, evens out loudness, adds 0.3 s of lead-in (phones clip the first
    moment of a sound), and writes a mono 48 kbit/s mp3. Returns its length in seconds."""
    trim = 'silenceremove=start_periods=1:start_threshold=-50dB'
    af = f'{trim},areverse,{trim},areverse,adelay=300,loudnorm=I=-16:TP=-1.5:LRA=11,apad=pad_dur=0.3'
    mp3.parent.mkdir(parents=True, exist_ok=True)
    tmp = mp3.with_suffix('.tmp.mp3')
    run([ffmpeg(), '-y', '-loglevel', 'error', '-i', wav, '-af', af, '-ac', '1', '-ar', '44100', '-b:a', '48k',
         '-map_metadata', '-1', '-id3v2_version', '0', tmp])
    os.replace(tmp, mp3)
    probe = subprocess.run([ffmpeg(), '-i', mp3, '-f', 'null', '-'], capture_output=True, text=True).stderr
    for line in reversed(probe.splitlines()):
        if 'time=' in line:
            t = line.split('time=')[1].split()[0]
            h, m, s = t.split(':')
            return round(int(h) * 3600 + int(m) * 60 + float(s), 2)
    return 0.0


# ---------------------------------------------------------------- git

def git(*args: str, check: bool = True, capture: bool = False) -> str:
    r = subprocess.run(['git', '-C', str(ROOT), *args], check=check, capture_output=capture, text=True)
    return (r.stdout or '').strip()


def commit(message: str) -> bool:
    git('add', '-A', 'packs', 'refs')
    if not git('status', '--porcelain', 'packs', 'refs', capture=True):
        return False
    git('commit', '--quiet', '-m', message)
    return True


def push() -> None:
    for attempt in range(4):
        try:
            git('pull', '--rebase', '--quiet', 'origin', 'main')
            git('push', '--quiet', 'origin', 'HEAD:main')
            return
        except subprocess.CalledProcessError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt * 2)


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description='Render the game\'s text cards into speech and push them.')
    ap.add_argument('--pack', action='append', default=[], help='only this pack (repeatable)')
    ap.add_argument('--game', help='use this game repo checkout instead of .work/year-of-the-game')
    ap.add_argument('--no-update', action='store_true', help='don\'t update the game repo checkout')
    ap.add_argument('--dry-run', action='store_true', help='only say what would be rendered')
    ap.add_argument('--limit', type=int, default=0, help='render at most this many clips (a quick try)')
    ap.add_argument('--force', action='store_true', help='render every clip again')
    ap.add_argument('--cpu', action='store_true', help='don\'t use the graphics card')
    ap.add_argument('--reinstall', action='store_true', help='rebuild the engines\' environments')
    ap.add_argument('--no-push', action='store_true', help='commit but don\'t push')
    args = ap.parse_args()

    voices = load_json(RENDER / 'voices.json')
    engines = load_json(RENDER / 'engines.json')
    card = {} if args.cpu else gpu()
    if card:
        say(f'GPU: {card.get("name")}, {card.get("vram", "?")} GB', 'grey')
    else:
        say('No NVIDIA card in use: engines that need one will be slow.' if not args.cpu else 'Using the processor (-Cpu).', 'yellow')

    game = game_checkout(args.game, not args.no_update)
    head = subprocess.run(['git', '-C', str(game), 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True).stdout.strip() or '?'
    packs = text_cards(game, set(args.pack))
    if not packs:
        say('No text cards found (cards with a "text" field in the game repo\'s packs).', 'yellow')

    # Plan: what each pack needs.
    plan: list[dict] = []
    removed: dict[str, list[str]] = {}
    unchanged = 0
    for pid, cards in packs.items():
        manifest = load_json(PACKS / pid / 'manifest.json', {'cards': {}})
        ids = {c['id'] for c in cards}
        gone = [cid for cid in manifest['cards'] if cid not in ids]
        if gone:
            removed[pid] = gone
        for c in cards:
            vname = pick_voice(voices, pid, c['lang'])
            if not vname:
                say(f'  {pid}/{c["id"]}: no voice for language "{c["lang"]}" in voices.json, skipped', 'yellow')
                continue
            vcfg = voices['voices'][vname]
            ecfg = engines[vcfg['engine']]
            ref_hash = ''
            if vcfg.get('ref'):
                ref_wav = REFS / f'{vcfg["ref"]}.wav'
                ref_hash = sha(ref_wav.read_bytes())[:16] if ref_wav.exists() else 'pending'
            th = text_hash(c['lang'], c['spoken'])
            rh = sha(json.dumps([th, vname, vcfg, ecfg.get('version', 1), ref_hash, ENCODE_VERSION], sort_keys=True))[:16]
            old = manifest['cards'].get(c['id'])
            mp3 = PACKS / pid / f'{c["id"]}.mp3'
            if not args.force and old and old.get('render') == rh and mp3.exists():
                unchanged += 1
                continue
            plan.append({**c, 'pack': pid, 'voice': vname, 'textHash': th, 'render': rh, 'new': old is None})
    # Packs with no text cards left: drop their audio too.
    for d in sorted(p for p in PACKS.glob('*') if p.is_dir()):
        if d.name not in packs and (not args.pack or d.name in args.pack) and (d / 'manifest.json').exists():
            removed[d.name] = list(load_json(d / 'manifest.json', {'cards': {}})['cards'])
    if args.limit:
        plan = plan[: args.limit]

    say(f'Game repo at {head}: {sum(len(c) for c in packs.values())} text cards in {len(packs)} packs; '
        f'{len(plan)} to render, {unchanged} up to date, {sum(len(v) for v in removed.values())} to remove.')
    if args.dry_run:
        for j in plan:
            say(f'  {"new" if j["new"] else "changed"}  {j["pack"]}/{j["id"]}  [{j["voice"]}]  {j["spoken"][:70]}')
        for pid, ids in removed.items():
            say(f'  remove   {pid}: {", ".join(ids)}')
        return

    # Remove audio of cards that are gone.
    for pid, ids in removed.items():
        manifest = load_json(PACKS / pid / 'manifest.json', {'cards': {}})
        for cid in ids:
            (PACKS / pid / f'{cid}.mp3').unlink(missing_ok=True)
            manifest['cards'].pop(cid, None)
        if manifest['cards']:
            save_json(PACKS / pid / 'manifest.json', manifest)
        else:
            shutil.rmtree(PACKS / pid, ignore_errors=True)
    if removed:
        commit(f'Remove audio of {sum(len(v) for v in removed.values())} cards no longer in the game (game {head})')

    # Render, one engine+voice at a time so each model loads once.
    failed: list[str] = []
    done = 0
    started = time.time()
    by_voice: dict[str, list[dict]] = {}
    for j in plan:
        by_voice.setdefault(j['voice'], []).append(j)
    for vname, jobs in by_voice.items():
        vcfg = dict(voices['voices'][vname])
        ecfg = engines[vcfg['engine']]
        if vcfg.get('ref'):
            vcfg['refWav'] = str(ensure_ref(vcfg['ref'], voices, engines, card, args))
            vcfg['refText'] = voices.get('refs', {}).get(vcfg['ref'], {}).get('text', '')
            # A just-made reference changes the render hash: work it out again.
            ref_hash = sha(Path(vcfg['refWav']).read_bytes())[:16]
            for j in jobs:
                j['render'] = sha(json.dumps([j['textHash'], vname, voices['voices'][vname], ecfg.get('version', 1), ref_hash, ENCODE_VERSION], sort_keys=True))[:16]
        if ecfg.get('needsGpu') and not card and not args.cpu:
            say(f'{vname}: {vcfg["engine"]} needs an NVIDIA card; skipping {len(jobs)} clips (use -Cpu to run it anyway, slowly).', 'yellow')
            failed += [f'{j["pack"]}/{j["id"]}' for j in jobs]
            continue
        py = ensure_venv(ecfg['group'], ecfg, card, args.cpu, args.reinstall)
        say(f'Rendering {len(jobs)} clips with {vname} ({vcfg["engine"]})...', 'cyan')
        with tempfile.TemporaryDirectory() as tmp:
            for j in jobs:
                j['out'] = str(Path(tmp) / f'{j["pack"]}__{j["id"]}.wav')
            jf = Path(tmp) / 'jobs.json'
            save_json(jf, {'engine': vcfg['engine'], 'voice': vcfg, 'cache': str(CACHE), 'cpu': args.cpu,
                           'jobs': [{'text': j['spoken'], 'lang': j['lang'], 'out': j['out'], 'seed': int(j['textHash'][:8], 16)} for j in jobs]})
            env = {**os.environ, 'HF_HOME': str(CACHE / 'huggingface'), 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
            proc = subprocess.Popen([str(py), str(RENDER / 'worker.py'), str(jf)], stdout=subprocess.PIPE, text=True, env=env, encoding='utf-8')
            by_out = {j['out']: j for j in jobs}
            touched: set[str] = set()
            for line in proc.stdout:
                line = line.rstrip()
                if not line.startswith('{'):
                    say(f'  {line}', 'grey')
                    continue
                msg = json.loads(line)
                j = by_out.get(msg.get('out', ''))
                if not j:
                    continue
                if msg.get('error'):
                    say(f'  failed {j["pack"]}/{j["id"]}: {msg["error"]}', 'red')
                    failed.append(f'{j["pack"]}/{j["id"]}')
                    continue
                secs = to_mp3(Path(j['out']), PACKS / j['pack'] / f'{j["id"]}.mp3')
                manifest_path = PACKS / j['pack'] / 'manifest.json'
                manifest = load_json(manifest_path, {'cards': {}})
                manifest['pack'] = j['pack']
                manifest['cards'][j['id']] = {
                    'textHash': j['textHash'], 'render': j['render'], 'voice': vname, 'engine': vcfg['engine'],
                    'licence': voices['voices'][vname].get('licence', ''), 'seconds': secs, 'lang': j['lang'],
                }
                save_json(manifest_path, manifest)
                touched.add(j['pack'])
                done += 1
                say(f'  {done}/{len(plan)}  {j["pack"]}/{j["id"]}  {secs:.1f} s  ({msg.get("took", 0):.1f} s to make)')
                if done % 25 == 0:
                    commit(f'Render {done} clips so far (game {head})')
            if proc.wait():
                say(f'{vname}: the engine stopped with an error (code {proc.returncode}); see the lines above.', 'red')
                failed += [f'{j["pack"]}/{j["id"]}' for j in jobs if not (PACKS / j['pack'] / f'{j["id"]}.mp3').exists()
                           or load_json(PACKS / j['pack'] / 'manifest.json', {'cards': {}})['cards'].get(j['id'], {}).get('render') != j['render']]

    if done:
        commit(f'Render {done} clips (game {head})')
    took = time.time() - started
    say()
    say(f'Done: {done} rendered in {took / 60:.1f} min, {unchanged} were up to date, '
        f'{sum(len(v) for v in removed.values())} removed, {len(set(failed))} failed.', 'green' if not failed else 'yellow')
    if failed:
        say('  Failed: ' + ', '.join(sorted(set(failed))[:30]) + (' ...' if len(set(failed)) > 30 else ''), 'yellow')
    has_remote = git('rev-parse', '--verify', '--quiet', 'origin/main', check=False, capture=True)
    ahead = git('rev-list', '--count', 'origin/main..HEAD' if has_remote else 'HEAD', check=False, capture=True)
    if args.no_push:
        say('Not pushed (-NoPush).', 'yellow')
    elif ahead not in ('', '0'):
        say('Pushing to GitHub...', 'cyan')
        try:
            push()
            say('Pushed. The next game build picks the audio up.', 'green')
        except subprocess.CalledProcessError:
            fail('Pushing failed: check that git is signed in to GitHub, then run this again (nothing is lost; it pushes what is committed).')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
