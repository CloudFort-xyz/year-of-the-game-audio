"""eSpeak NG: robotic, but needs nothing but the espeak-ng program. For testing the pipeline only,
never for real packs. Voice = {"name": "hu"}."""
import shutil
import subprocess
from pathlib import Path


def load(voice: dict, cache: Path, cpu: bool):
    exe = shutil.which('espeak-ng')
    if not exe:
        raise RuntimeError('espeak-ng is not installed')
    return {'exe': exe, 'name': voice.get('name')}


def synth(state, text: str, lang: str, out: Path, seed: int) -> None:
    subprocess.run([state['exe'], '-v', state['name'] or lang, '-w', str(out), text], check=True)
