"""Piper (github.com/OHF-Voice/piper1-gpl): fast, runs on the processor. Voice = {"model": "hu_HU-anna-medium"}.
Voices come from huggingface.co/rhasspy/piper-voices; each voice's MODEL_CARD there gives its licence."""
import urllib.request
import wave
from pathlib import Path

BASE = 'https://huggingface.co/rhasspy/piper-voices/resolve/main'


def fetch(name: str, cache: Path) -> Path:
    locale, speaker, quality = name.split('-', 2)
    folder = cache / 'piper'
    folder.mkdir(parents=True, exist_ok=True)
    for suffix in ('.onnx', '.onnx.json'):
        target = folder / f'{name}{suffix}'
        if not target.exists():
            url = f'{BASE}/{locale.split("_")[0]}/{locale}/{speaker}/{quality}/{name}{suffix}?download=true'
            print(f'downloading {name}{suffix}', flush=True)
            tmp = target.with_suffix(target.suffix + '.part')
            urllib.request.urlretrieve(url, tmp)
            tmp.replace(target)
    return folder / f'{name}.onnx'


try:  # piper-tts 1.9 renamed the package; 'piper' still works until 2.0
    import piper_tts as piper
except ImportError:
    import piper


def load(voice: dict, cache: Path, cpu: bool):
    config = piper.SynthesisConfig(speaker_id=voice.get('speaker'), sentence_silence=voice.get('sentenceSilence', 0.25))
    return {'voice': piper.PiperVoice.load(str(fetch(voice['model'], cache))), 'config': config}


def synth(state, text: str, lang: str, out: Path, seed: int) -> None:
    with wave.open(str(out), 'wb') as wf:
        state['voice'].synthesize_wav(text, wf, syn_config=state['config'])
