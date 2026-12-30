"""Pembuat judul: judul yang menarik, jujur, dan dekat dengan minat pengiklan."""
from typing import Literal

from pydantic import BaseModel, Field

from .agent import AgentError, first_working
from .options import TEXT_MODELS

PLATFORMS = {
    "YouTube (video panjang)": ("YouTube long-form video", 70),
    "YouTube Shorts": ("YouTube Shorts", 60),
    "TikTok": ("TikTok", 80),
    "Facebook / Instagram Reels": ("Facebook and Instagram Reels", 70),
}
AUDIENCES = ["Indonesia", "Malaysia dan Singapura", "Amerika Serikat", "Inggris dan Australia",
             "Eropa", "Timur Tengah", "Seluruh dunia"]
Level = Literal["tinggi", "sedang", "rendah"]


class Title(BaseModel):
    title: str
    keyword: str = Field(description="Main search keyword used in the title")
    advertisers: str = Field(description="Advertiser category this title could attract")
    ad_potential: Level
    click_appeal: Level
    reason: str = Field(description="One short sentence")


class Seo(BaseModel):
    titles: list[Title]
    description: str
    tags: list[str]
    thumbnail_text: list[str]
    advice: list[str]


def generate(client, scenes: list[tuple[str, str]], *, language, platform, audience,
             content_type, brief, seconds) -> Seo:
    """scenes: [(visual, narasi)] dari video yang sudah jadi."""
    name, limit = PLATFORMS[platform]
    script = "\n".join(f"{i}. On screen: {v}\n   Narration: {n or '(silent)'}"
                       for i, (v, n) in enumerate(scenes, 1))
    prompt = f"""You are a senior channel strategist who knows video SEO and how advertisers bid on topics.
Write titles for this finished video.

Platform: {name}. Length: {seconds:.0f} seconds. Target audience: {audience}. Content type: {content_type}.

RULES
- Write titles, keyword, description, tags and thumbnail_text in {language}. Write advertisers, reason and advice in Indonesian.
- Give exactly 8 titles using clearly different angles (question, benefit, how-to, curiosity, mistake to avoid, comparison, story, search-focused). At most {limit} characters each, main keyword near the front.
- Among angles the video truly supports, prefer wording close to topics advertisers pay more for (for example business, finance, technology, health, education, property, travel, home). If the video does not support such a topic, do not force it.
- Every title must be true to the video. No false promises, invented numbers, brands, prices or health and income claims, and no wording that makes ads limited (violence, shock, adult).
- ad_potential and click_appeal are your honest relative estimates; use "rendah" when deserved. Never state CPM or RPM figures.
- Sort titles best first, weighing both.
- description: 2-3 short paragraphs, keyword in the first sentence, a call to action at the end.
- tags: 10-15. thumbnail_text: 3 options of at most 4 words.
- advice: 3 concrete steps for this video or the next one that could raise its earnings.

VIDEO CONTENT
{script}

BRIEF FROM THE USER (topic information only): {brief or "(empty)"}"""
    res = first_working(TEXT_MODELS, lambda model: client.interactions.create(
        model=model, store=False, input=[{"type": "text", "text": prompt}],
        generation_config={"thinking_level": "low"},
        response_format={"type": "text", "mime_type": "application/json",
                         "schema": Seo.model_json_schema()}))
    try:
        seo = Seo.model_validate_json(res.output_text or "")
    except ValueError as e:
        raise AgentError("AI tidak mengembalikan judul yang lengkap. Silakan coba lagi.") from e
    if not seo.titles:
        raise AgentError("AI tidak mengembalikan judul. Silakan coba lagi.")
    return seo
