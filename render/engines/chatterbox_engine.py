"""Chatterbox (github.com/resemble-ai/chatterbox, MIT): natural English, clones a voice from a short
reference clip. Needs an NVIDIA card to be practical. Every clip carries Resemble's inaudible Perth
watermark. Voice = {"ref": "cori", "exaggeration": 0.5, "cfgWeight": 0.5}."""
from pathlib import Path


def load(voice: dict, cache: Path, cpu: bool):
    import torch
    from chatterbox.tts import ChatterboxTTS
    device = 'cuda' if torch.cuda.is_available() and not cpu else 'cpu'
    print(f'chatterbox on {device}' + (f' ({torch.cuda.get_device_name(0)})' if device == 'cuda' else ''), flush=True)
    return {'model': ChatterboxTTS.from_pretrained(device=device), 'voice': voice}


def synth(state, text: str, lang: str, out: Path, seed: int) -> None:
    import torch
    import torchaudio
    torch.manual_seed(seed)
    v = state['voice']
    wav = state['model'].generate(text, audio_prompt_path=v.get('refWav'),
                                  exaggeration=v.get('exaggeration', 0.5), cfg_weight=v.get('cfgWeight', 0.5))
    torchaudio.save(str(out), wav, state['model'].sr)
