"""Runs inside an engine's virtual environment: loads one voice once, then speaks every job into a wav.

Usage: python worker.py jobs.json. jobs.json holds {engine, voice, cache, cpu, jobs: [{text, lang, out, seed}]}.
Prints one JSON line per job ({out, took} or {out, error}); anything else it prints is shown as is.
An engine is render/engines/<name>_engine.py with load(voice, cache, cpu) -> state and
synth(state, text, lang, out_wav, seed). (The _engine suffix keeps it from hiding the real library.)
"""
import importlib
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'engines'))


def main() -> None:
    spec = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    engine = importlib.import_module(f'{spec["engine"]}_engine')
    t = time.time()
    state = engine.load(spec['voice'], Path(spec['cache']), bool(spec.get('cpu')))
    print(f'{spec["engine"]} loaded in {time.time() - t:.1f} s', flush=True)
    for job in spec['jobs']:
        t = time.time()
        try:
            Path(job['out']).parent.mkdir(parents=True, exist_ok=True)
            engine.synth(state, job['text'], job['lang'], Path(job['out']), int(job.get('seed', 0)))
            print(json.dumps({'out': job['out'], 'took': round(time.time() - t, 2)}), flush=True)
        except Exception as e:  # one bad card must not stop the rest
            traceback.print_exc(file=sys.stdout)
            print(json.dumps({'out': job['out'], 'error': f'{type(e).__name__}: {e}'[:300]}), flush=True)


if __name__ == '__main__':
    main()
