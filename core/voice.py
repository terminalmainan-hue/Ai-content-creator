"""Naskah -> file WAV memakai Gemini TTS."""
import base64

from .agent import AgentError, first_working
from .options import TTS_MODELS


def synthesize(client, text: str, out_path: str, *, model: str, voice: str, style: str) -> str:
    block = {"type": "text", "text": text}
    if style:
        block["annotations"] = [{"type": "speech_metadata", "style": style}]
    models = [model] + [m for m in TTS_MODELS.values() if m != model]
    res = first_working(models, lambda name: client.interactions.create(
        model=name, store=False,
        api_version="v1beta",  # model suara belum ada di API versi v1
        input=[{"type": "user_input", "content": [block]}],
        response_format={"type": "audio", "mime_type": "audio/wav"},
        generation_config={"speech_config": [{"voice": voice}]},
    ))
    audio = res.output_audio
    if not audio or not audio.data:
        raise AgentError("AI tidak menghasilkan suara untuk satu adegan. Coba ubah sedikit naskahnya.")
    with open(out_path, "wb") as f:
        f.write(base64.b64decode(audio.data))
    return out_path
