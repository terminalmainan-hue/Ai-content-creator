"""AI Content Creator: gambar/video tanpa suara -> naskah -> voice over -> video."""
import hmac
import io
import os
import re
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import streamlit as st

from core import agent, seo, video, voice
from core.options import (CONTENT_TYPES, LANGUAGES, MAX_VIDEOS, PARTS, SIZES, TONES,
                          TTS_MODELS, VOICES)

IMAGE_EXT = {"jpg", "jpeg", "png", "webp"}
VIDEO_EXT = {"mp4", "mov", "webm", "mkv", "avi", "m4v"}
JOIN, SPLIT = "Gabung jadi 1 video", "Kirim per adegan"

st.set_page_config(page_title="AI Content Creator", page_icon="🎬", layout="wide")
S = st.session_state


def secret(name: str) -> str:
    try:
        return str(st.secrets.get(name, "")) or os.environ.get(name, "")
    except Exception:  # secrets.toml belum dibuat
        return os.environ.get(name, "")


def gate():
    pw = secret("APP_PASSWORD")
    if not pw or S.get("unlocked"):
        return
    st.title("AI Content Creator")
    typed = st.text_input("Kata sandi", type="password")
    if typed and hmac.compare_digest(typed.encode(), pw.encode()):
        S.unlocked = True
        st.rerun()
    if typed:
        st.error("Kata sandi salah.")
    st.stop()


def new_workdir() -> str:
    old = S.pop("tmp", None)
    if old:
        old.cleanup()
    S.tmp = tempfile.TemporaryDirectory(prefix="acc_")
    return S.tmp.name


def slug(text: str) -> str:
    return re.sub(r"[^\w]+", "-", text.lower()).strip("-")[:50] or "video"


def show_error(e: Exception):
    if isinstance(e, agent.AgentError):
        st.error(str(e))
    elif isinstance(e, video.VideoError):
        st.error("Video gagal diproses. Coba ubah filenya ke MP4 (H.264) atau JPG.")
        st.code(str(e))
    else:
        st.error(f"Terjadi galat: {type(e).__name__}: {str(e)[:400]}")


gate()

# ---------------------------------------------------------------- pengaturan
with st.sidebar:
    st.header("Pengaturan")
    api_key = secret("GEMINI_API_KEY")
    if not api_key:
        api_key = st.text_input("Gemini API key", type="password",
                                help="Buat di aistudio.google.com/apikey. Hanya dipakai selama sesi ini.")

    st.subheader("Naskah")
    lang_label = st.selectbox("Bahasa", list(LANGUAGES))
    content_type = st.selectbox("Jenis konten", CONTENT_TYPES)

    st.subheader("Voice over")
    gender = st.radio("Suara", list(VOICES), horizontal=True)
    voices = VOICES[gender]
    voice_name = st.selectbox("Karakter suara", list(voices),
                              format_func=lambda v: f"{v} ({voices[v]})")
    tone_label = st.selectbox("Tone", list(TONES))
    tone_extra = st.text_input("Tone tambahan (opsional)",
                               placeholder="mis. berbisik, penuh rasa kagum")
    speed = st.slider("Kecepatan bicara", 0.8, 1.3, 1.0, 0.05)
    tts_model = TTS_MODELS[st.selectbox("Mesin suara", list(TTS_MODELS))]

    st.subheader("Video")
    ratio = st.radio("Format", ["9:16", "16:9"], horizontal=True)
    quality = st.radio("Resolusi", ["720p", "1080p"], horizontal=True)
    fit_label = st.radio("Jika ukuran tidak pas", ["Latar blur", "Potong penuh"], horizontal=True)
    subtitles = st.checkbox("Tampilkan subtitle", True)
    image_seconds = st.slider("Target durasi per gambar (detik)", 3, 12, 5)
    auto_fit = st.checkbox("Ringkas naskah otomatis bila melebihi durasi klip", True)

language, rate = LANGUAGES[lang_label]
style = ", ".join(x for x in (TONES[tone_label], tone_extra.strip()) if x)

# ---------------------------------------------------------------- langkah 1
st.title("🎬 AI Content Creator")
mode = st.segmented_control("Menu", [JOIN, SPLIT], default=JOIN, label_visibility="collapsed") or JOIN
st.caption("Semua gambar dan video dirangkai menjadi satu video utuh." if mode == JOIN else
           "Setiap adegan menjadi file video sendiri, bisa diunduh satu per satu atau sekaligus (ZIP).")

st.subheader("1. Unggah gambar atau video")
FIVE, FREE = "5 bagian (opening sampai closing)", "Bebas (banyak file sekaligus)"
layout = st.radio("Susunan", [FIVE, FREE], horizontal=True)
TYPES = sorted(IMAGE_EXT | VIDEO_EXT)
if layout == FIVE:
    st.caption("Isi 1 sampai 5 bagian, satu file per bagian. Satu bagian menjadi satu adegan, "
               "dan bagian yang kosong dilewati.")
    items = []
    for i, (part, hint, job) in enumerate(PARTS, 1):
        with st.container(border=True):
            left, right = st.columns([3, 2])
            f = left.file_uploader(f"**{i}. {part}**: {hint}", type=TYPES, key=f"part_{i}")
            note = right.text_input("Catatan (opsional)", key=f"note_{i}", max_chars=300,
                                    placeholder="Hal yang harus disebut")
        if f:
            items.append((f, {"label": part, "role": job, "note": note.strip()}))
else:
    items = [(f, {}) for f in st.file_uploader(
        "Urutan unggahan menjadi urutan adegan", accept_multiple_files=True, type=TYPES) or []]
brief = st.text_area("Arahan untuk AI (opsional)", height=80,
                     placeholder="Nama produk, target penonton, pesan utama, ajakan di akhir...")

if st.button("Analisis dan buat naskah", type="primary", disabled=not items):
    if not api_key:
        st.error("Isi Gemini API key di bilah samping terlebih dahulu.")
        st.stop()
    if sum(f.name.rsplit(".", 1)[-1].lower() in VIDEO_EXT for f, _ in items) > MAX_VIDEOS:
        st.error(f"Maksimal {MAX_VIDEOS} video sekali proses. Kurangi videonya, atau kerjakan per bagian.")
        st.stop()
    for k in ("plan", "results", "media", "preview", "seo"):
        S.pop(k, None)
    try:
        with st.status("AI sedang bekerja...", expanded=True) as status:
            wd, media = new_workdir(), []
            st.write("Membaca file")
            for i, (f, extra) in enumerate(items, 1):
                ext = f.name.rsplit(".", 1)[-1].lower()
                path = os.path.join(wd, f"media_{i}.{ext}")
                with open(path, "wb") as out:
                    out.write(f.getbuffer())
                kind = "image" if ext in IMAGE_EXT else "video"
                media.append({"path": path, "kind": kind, "name": f.name,
                              "duration": video.duration(path) if kind == "video" else 0.0, **extra})
            # Berjalan di belakang layar supaya tahap dan waktunya terus terlihat.
            stages, shown, t0 = [], 0, time.time()
            with ThreadPoolExecutor(1) as pool:
                job = pool.submit(
                    agent.analyze, agent.make_client(api_key), media, language=language,
                    rate=rate, content_type=content_type, tone=style, brief=brief.strip(),
                    image_seconds=image_seconds, say=stages.append)
                while not job.done():
                    for line in stages[shown:]:
                        st.write(line)
                        shown += 1
                    status.update(label=f"AI sedang bekerja... {time.time() - t0:.0f} detik")
                    time.sleep(1)
                plan, notes = job.result()
            S.plan, S.media, S.notes = plan, media, notes
            S.run = S.get("run", 0) + 1
            status.update(label="Naskah siap", state="complete", expanded=False)
    except Exception as e:
        show_error(e)

if "plan" not in S:
    st.stop()

# ---------------------------------------------------------------- langkah 2
plan, media = S.plan, S.media
st.divider()
st.subheader("2. Periksa naskah")
for n in S.notes:
    st.warning(n)
title = st.text_input("Judul", plan.title, key=f"title_{S.run}")

edited = []
for i, sc in enumerate(plan.scenes, 1):
    m = media[sc.media_index - 1]
    with st.container(border=True):
        left, right = st.columns([1, 3])
        with left:
            if m["kind"] == "image":
                st.image(m["path"])
            else:
                st.video(m["path"], start_time=int(sc.start_s))
        with right:
            when = "gambar" if m["kind"] == "image" else f"{sc.start_s:.1f}-{sc.end_s:.1f} detik"
            part = f": {m['label']}" if m.get("label") else ""
            use = st.checkbox(f"**Adegan {i}{part}** ({when})", True, key=f"use_{S.run}_{i}")
            st.caption(sc.visual)
            text = st.text_area("Narasi", sc.narration, key=f"nar_{S.run}_{i}", height=90,
                                help="Boleh memakai penanda <short pause>, <laugh>, atau <sigh>. "
                                     "Kosongkan untuk adegan tanpa suara.")
    if use:
        edited.append((i, sc, m, text.strip()))

with st.expander("Caption, hashtag, dan prompt Google Flow"):
    tags = " ".join("#" + h.lstrip("#").replace(" ", "") for h in plan.hashtags)
    st.code(f"{plan.caption}\n\n{tags}", language=None, wrap_lines=True)
    flow = "\n\n".join(f"[Adegan {i} | {ratio}]\n{s.flow_prompt}"
                       for i, s in enumerate(plan.scenes, 1) if s.flow_prompt)
    st.code(flow, language=None, wrap_lines=True)
    st.download_button("Unduh prompt Flow (.txt)", flow, f"{slug(title)}-flow.txt")

# ---------------------------------------------------------------- langkah 3
st.subheader("3. Buat voice over dan video")
music = st.file_uploader("Musik latar (opsional, pastikan Anda punya haknya)", type=["mp3", "wav", "m4a"])
music_vol = st.slider("Volume musik", 0.05, 0.6, 0.2, 0.05) if music else 0.0

c1, c2 = st.columns([1, 3])
if c1.button("Coba suara", disabled=not any(e[3] for e in edited)):
    try:
        with st.spinner("Membuat contoh suara"):
            S.preview = voice.synthesize(
                agent.make_client(api_key), next(e[3] for e in edited if e[3]),
                os.path.join(S.tmp.name, "preview.wav"),
                model=tts_model, voice=voice_name, style=style)
    except Exception as e:
        show_error(e)
if S.get("preview"):
    c2.audio(S.preview)

if st.button("Buat video", type="primary", disabled=not edited):
    S.pop("results", None)
    S.pop("seo", None)
    wd = S.tmp.name
    size = SIZES[(ratio, quality)]
    bar = st.progress(0.0, "Menyiapkan")
    try:
        client = agent.make_client(api_key)
        scenes = []
        for n, (i, sc, m, text) in enumerate(edited):
            opts = dict(model=tts_model, voice=voice_name, style=style)
            audio, note = None, ""
            if text:
                bar.progress(n / len(edited), f"Adegan {i}: membuat suara")
                audio = voice.synthesize(client, text, os.path.join(wd, f"voice_{i}.wav"), **opts)
                room = sc.end_s - sc.start_s - video.LEAD - video.TAIL
                limit = room * max(video.MAX_TEMPO, speed)
                spoken = video.duration(audio)
                if m["kind"] == "video" and auto_fit and room > 1 and spoken > limit:
                    bar.progress(n / len(edited), f"Adegan {i}: menyesuaikan naskah dengan durasi")
                    text = agent.shorten(client, text, language, 0.92 * limit / spoken)
                    audio = voice.synthesize(client, text, audio, **opts)
                    note = "Naskah diringkas agar pas dengan klip."
            bar.progress((n + 0.5) / len(edited), f"Adegan {i}: merakit video")
            r = video.render_scene(
                idx=i, kind=m["kind"], path=m["path"], start=sc.start_s, end=sc.end_s,
                audio=audio, narration=text, workdir=wd, size=size,
                fit="crop" if fit_label == "Potong penuh" else "blur",
                subtitles=subtitles, image_seconds=image_seconds, speed=speed)
            if r["frozen"] > 0.3:
                note += f" Gambar terakhir ditahan {r['frozen']:.1f} detik agar suara selesai."
            r.update(idx=i, part=m.get("label", ""), text=text, visual=sc.visual, note=note.strip())
            scenes.append(r)

        bar.progress(0.95, "Menyelesaikan")
        music_path = None
        if music:
            music_path = os.path.join(wd, "music." + music.name.rsplit(".", 1)[-1].lower())
            with open(music_path, "wb") as f:
                f.write(music.getbuffer())
        final = None
        if mode == JOIN:
            final = video.join([s["path"] for s in scenes], os.path.join(wd, "gabungan.mp4"), wd)
            if music_path:
                final = video.add_music(final, music_path, music_vol, os.path.join(wd, "final.mp4"))
        elif music_path:
            for s in scenes:
                s["path"] = video.add_music(s["path"], music_path, music_vol,
                                            s["path"].replace(".mp4", "_musik.mp4"))
        S.results = {"mode": mode, "scenes": scenes, "final": final, "title": title}
        bar.empty()
    except Exception as e:
        bar.empty()
        show_error(e)

# ---------------------------------------------------------------- hasil
if S.get("results"):
    R = S.results
    name = slug(R["title"])
    st.divider()
    st.subheader("Hasil")
    offset, all_cues = 0.0, []
    for s in R["scenes"]:
        all_cues += [(a + offset, b + offset, t) for a, b, t in s["cues"]]
        offset += s["duration"]
        if s["note"]:
            st.info(f"Adegan {s['idx']}: {s['note']}")

    if R["mode"] == JOIN:
        left, right = st.columns([1, 1])
        left.video(R["final"])
        with right:
            with open(R["final"], "rb") as f:
                st.download_button("Unduh video (MP4)", f.read(), f"{name}.mp4", "video/mp4", type="primary")
            st.download_button("Unduh subtitle (SRT)", video.srt(all_cues), f"{name}.srt")
            st.caption(f"{len(R['scenes'])} adegan, {offset:.1f} detik")
    else:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            for s in R["scenes"]:
                z.write(s["path"], f"{name}-adegan-{s['idx']:02d}.mp4")
                z.writestr(f"{name}-adegan-{s['idx']:02d}.srt", video.srt(s["cues"]))
        st.download_button("Unduh semua adegan (ZIP)", buf.getvalue(), f"{name}.zip", "application/zip",
                           type="primary")
        cols = st.columns(3)
        for k, s in enumerate(R["scenes"]):
            with cols[k % 3], st.container(border=True):
                st.markdown(f"**Adegan {s['idx']} {s['part']}** ({s['duration']:.1f} detik)")
                st.video(s["path"])
                with open(s["path"], "rb") as f:
                    st.download_button("Unduh", f.read(), f"{name}-adegan-{s['idx']:02d}.mp4",
                                       "video/mp4", key=f"dl_{s['idx']}")

    # ------------------------------------------------------------ langkah 4
    st.divider()
    st.subheader("4. Buat judul yang menarik")
    a, b = st.columns(2)
    platform = a.selectbox("Platform", list(seo.PLATFORMS))
    audience = b.selectbox("Target penonton", seo.AUDIENCES)
    if st.button("Buat ulang judul" if S.get("seo") else "Buat judul", type="primary"):
        try:
            with st.spinner("AI menyusun judul..."):
                S.seo = seo.generate(
                    agent.make_client(api_key), [(s["visual"], s["text"]) for s in R["scenes"]],
                    language=language, platform=platform, audience=audience,
                    content_type=content_type, brief=brief.strip(), seconds=offset)
                S.seo_run = S.get("seo_run", 0) + 1
        except Exception as e:
            show_error(e)

    if S.get("seo"):
        T = S.seo
        pick = st.radio(
            "Pilih judul", range(len(T.titles)), key=f"pick_{S.seo_run}",
            format_func=lambda i: T.titles[i].title,
            captions=[f"Potensi iklan {t.ad_potential}, daya klik {t.click_appeal} "
                      f"({len(t.title)} karakter)" for t in T.titles])
        t = T.titles[pick]
        st.info(f"**Kata kunci:** {t.keyword}  \n**Pengiklan yang mungkin cocok:** {t.advertisers}  \n"
                f"**Alasan:** {t.reason}")
        tag_text = ", ".join(x.strip().lstrip("#") for x in T.tags)
        st.caption("Judul")
        st.code(t.title, language=None, wrap_lines=True)
        st.caption("Deskripsi")
        st.code(T.description, language=None, wrap_lines=True)
        st.caption("Tag")
        st.code(tag_text, language=None, wrap_lines=True)
        st.markdown("**Teks thumbnail:** " + " | ".join(T.thumbnail_text))
        st.markdown("**Saran untuk menaikkan pendapatan**\n" + "\n".join(f"- {x}" for x in T.advice))
        st.download_button("Unduh judul dan deskripsi (.txt)",
                           f"{t.title}\n\n{T.description}\n\nTag: {tag_text}\n", f"{name}-judul.txt")
        st.caption("Potensi iklan adalah perkiraan AI, bukan data CPM/RPM. Angka sebenarnya bergantung pada "
                   "topik, negara penonton, durasi, dan musim iklan. Lihat di YouTube Studio > Analytics.")
