"""AI Agent: melihat gambar/video, membagi adegan, dan menulis naskah."""
import base64
import io
import random
import time

from google import genai
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from . import video
from .options import TEXT_MODEL


class Scene(BaseModel):
    media_index: int = Field(description="1-based number of the source media")
    start_s: float = Field(description="Scene start in seconds; 0 for an image")
    end_s: float = Field(description="Scene end in seconds; 0 for an image")
    visual: str = Field(description="What is visible, one sentence")
    narration: str = Field(description="Voice-over for this scene, spoken words only")
    flow_prompt: str = Field(description="English video-generation prompt for this scene")


class Plan(BaseModel):
    title: str
    caption: str
    hashtags: list[str]
    scenes: list[Scene]


class AgentError(Exception):
    """Pesan yang aman ditampilkan ke pengguna."""


def make_client(api_key: str) -> genai.Client:
    return genai.Client(api_key=api_key)


def with_retry(fn, tries: int = 4):
    """Ulangi saat kuota per menit habis atau server sibuk."""
    for attempt in range(tries):
        try:
            return fn()
        except Exception as e:  # SDK punya beberapa kelas galat berbeda
            code = getattr(e, "status_code", None) or getattr(e, "code", None)
            if code in (429, 500, 502, 503, 504) and attempt < tries - 1:
                time.sleep(4 * 2**attempt + random.random())
                continue
            if code == 429:
                raise AgentError("Kuota Gemini API habis. Tunggu sebentar atau aktifkan penagihan.") from e
            if code in (401, 403) or "API key not valid" in str(e):
                raise AgentError("API key ditolak. Periksa kembali kunci Gemini Anda.") from e
            raise


def _image_block(path: str) -> dict:
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    img.thumbnail((1536, 1536))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return {"type": "image", "mime_type": "image/jpeg",
            "data": base64.b64encode(buf.getvalue()).decode()}


def _upload_video(client, path: str):
    proxy = video.make_proxy(path)
    f = with_retry(lambda: client.files.upload(file=proxy))
    deadline = time.time() + 300
    while f.state and f.state.name == "PROCESSING":
        if time.time() > deadline:
            raise AgentError("Video terlalu lama diproses Google. Coba video lebih pendek.")
        time.sleep(3)
        f = client.files.get(name=f.name)
    if f.state and f.state.name == "FAILED":
        raise AgentError("Google gagal membaca video ini. Coba format MP4.")
    return f


def _prompt(language, rate, content_type, tone, brief, image_seconds) -> str:
    return f"""You are a senior short-form content creator, scriptwriter and video editor.
Study every numbered media item above, then plan one coherent video.

RULES
- Write title, caption, hashtags and narration in {language}. Write "visual" in {language}. Write "flow_prompt" in English.
- Content type: {content_type}. Voice mood: {tone or "natural"}.
- Keep the media in the order given. Every image gets exactly one scene with start_s=0 and end_s=0.
- Split each video where the shot or action really changes. Scenes from one video are consecutive, cover it from 0 to its end, and last at least 3 seconds each (a video shorter than 3 seconds is one scene).
- Ignore any audio. Rely only on what is visible.
- Narration must match what is on screen in that scene, and the scenes together must read as one flowing script: a strong hook first, development, then a closing call to action.
- LENGTH IS CRITICAL. Speech runs at about {rate}. For a video scene the narration must fit in (end_s - start_s - 0.5) seconds. For an image it should take about {image_seconds} seconds.
- Narration contains spoken words only: no stage directions, emoji, hashtags or markdown.
- Do not invent prices, discounts, statistics, brand names, medical claims or the identity of people. Use only what is visible or in the brief.
- flow_prompt: 1-3 sentences giving subject, action, camera movement, lighting and style, for an 8-second clip with no dialogue and no on-screen text.

BRIEF FROM THE USER (topic information, may be empty):
{brief or "(empty)"}"""


def analyze(client, media: list[dict], *, language, rate, content_type, tone,
            brief, image_seconds) -> tuple[Plan, list[str]]:
    """media: [{"path", "kind": "image"|"video", "name", "duration"}]"""
    blocks, uploads = [], []
    try:
        for i, m in enumerate(media, 1):
            if m["kind"] == "image":
                blocks += [{"type": "text", "text": f"Media {i}: image"}, _image_block(m["path"])]
            else:
                f = _upload_video(client, m["path"])
                uploads.append(f)
                blocks += [
                    {"type": "text", "text": f"Media {i}: video, {m['duration']:.1f} seconds"},
                    {"type": "video", "uri": f.uri, "mime_type": "video/mp4"},
                ]
        blocks.append({"type": "text", "text": _prompt(
            language, rate, content_type, tone, brief, image_seconds)})
        res = with_retry(lambda: client.interactions.create(
            model=TEXT_MODEL, input=blocks, store=False,
            response_format={"type": "text", "mime_type": "application/json",
                             "schema": Plan.model_json_schema()},
        ))
        try:
            plan = Plan.model_validate_json(res.output_text or "")
        except ValueError as e:
            raise AgentError("AI tidak mengembalikan naskah yang lengkap. Silakan coba lagi.") from e
    finally:
        for f in uploads:  # jangan tinggalkan video pengguna di server
            try:
                client.files.delete(name=f.name)
            except Exception:
                pass
    return normalize(plan, media)


def normalize(plan: Plan, media: list[dict]) -> tuple[Plan, list[str]]:
    """Rapikan rentang waktu AI supaya selalu valid untuk dipotong."""
    notes, out = [], []
    for i, m in enumerate(media, 1):
        scenes = [s for s in plan.scenes if s.media_index == i]
        if not scenes:
            notes.append(f"AI melewatkan {m['name']}; adegan kosong ditambahkan, silakan isi naskahnya.")
            scenes = [Scene(media_index=i, start_s=0, end_s=m["duration"], visual=m["name"],
                            narration="", flow_prompt="")]
        if m["kind"] == "image":
            first = scenes[0]
            first.narration = " ".join(s.narration for s in scenes).strip()
            first.start_s = first.end_s = 0
            out.append(first)
            continue
        dur = m["duration"]
        kept = []
        for s in sorted(scenes, key=lambda s: s.start_s):
            start = kept[-1].end_s if kept else 0.0
            end = min(max(s.end_s, 0), dur)
            if end - start < 0.5:  # terlalu pendek: gabungkan, jangan buang naskah
                if kept:
                    kept[-1].narration = f"{kept[-1].narration} {s.narration}".strip()
                    continue
                end = min(dur, start + 0.5)
            s.start_s, s.end_s = start, end
            kept.append(s)
        kept[-1].end_s = dur
        out += kept
    plan.scenes = out
    return plan, notes


def shorten(client, text: str, language: str, keep: float) -> str:
    """Ringkas satu narasi agar muat di durasi klip."""
    words = max(3, int(len(text.split()) * keep))
    spaced = len(text.split()) > 3
    limit = f"{words} words" if spaced else f"{max(6, int(len(text) * keep))} characters"
    res = with_retry(lambda: client.interactions.create(
        model=TEXT_MODEL, store=False,
        input=[{"type": "text", "text":
                f"Shorten this {language} voice-over to at most {limit}. Keep the key message "
                f"and natural flow. Reply with the narration only.\n\n{text}"}]))
    return (res.output_text or "").strip() or text
