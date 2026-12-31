"""AI Content Creator: gambar/video tanpa suara -> naskah -> voice over -> video."""
import hmac
import io
import os
import re
import shutil
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st

from core import agent, project, seo, video, voice
from core.options import (AUTO_PATTERN, CONTENT_TYPES, LANGUAGES, MAX_VIDEOS, PARTS, SIZES,
                          TITLE_PATTERNS, TONES, TRANSITIONS, TTS_MODELS, VOICES)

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


FIVE, FREE = "5 bagian (opening sampai closing)", "Bebas (banyak file sekaligus)"
SAME_LANG = "Sama dengan naskah"
# Semua pengaturan memakai key "set_..." supaya bisa disimpan dan dipulihkan.
CHOICES = {"set_mode": [JOIN, SPLIT], "set_layout": [FIVE, FREE], "set_lang": LANGUAGES,
           "set_type": CONTENT_TYPES, "set_gender": VOICES, "set_tone": TONES, "set_tts": TTS_MODELS,
           "set_ratio": ["9:16", "16:9"], "set_quality": ["720p", "1080p"],
           "set_fit": ["Latar blur", "Potong penuh"], "set_platform": seo.PLATFORMS,
           "set_audience": seo.AUDIENCES, "set_trans": TRANSITIONS,
           "set_title_pattern": [AUTO_PATTERN, *TITLE_PATTERNS], "set_title_lang": [SAME_LANG, *LANGUAGES],
           **{f"set_voice_{g}": v for g, v in VOICES.items()}}
DEFAULTS = {"set_mode": JOIN, "set_speed": 1.0, "set_subs": True, "set_imgsec": 5, "set_autofit": True,
            "set_mvol": 0.2, "set_trsec": 0.6, "set_brief": "", "set_tone2": "",
            "set_title_details": "", "set_title_emoji": True}
RANGES = {"set_speed": (0.8, 1.3), "set_imgsec": (3, 12), "set_mvol": (0.05, 0.6), "set_trsec": (0.3, 1.2)}


def save_project(folder: Path):
    plan = S.get("plan")
    if plan:  # ambil naskah yang sudah diubah pengguna
        plan = plan.model_copy(deep=True)
        plan.title = S.get(f"title_{S.run}", plan.title)
        for i, sc in enumerate(plan.scenes, 1):
            sc.narration = S.get(f"nar_{S.run}_{i}", sc.narration)
    media, results, music = S.get("media", []), S.get("results"), S.get("music")
    base, files = os.path.basename, [m["path"] for m in media]
    if results:
        files += [x["path"] for x in results["scenes"]] + ([results["final"]] if results["final"] else [])
        results = {**results, "final": base(results["final"] or ""),
                   "scenes": [{**x, "path": base(x["path"])} for x in results["scenes"]]}
    if music:
        files.append(music)
    project.write(folder, {
        "version": 1, "time": time.time(), "title": plan.title if plan else "",
        "settings": {k: v for k, v in S.items() if k.startswith("set_") and isinstance(v, (str, int, float, bool))},
        "media": [{**m, "path": base(m["path"])} for m in media],
        "plan": plan.model_dump() if plan else None, "notes": S.get("notes", []),
        "used": [S.get(f"use_{S.run}_{i}", True) for i in range(1, len(plan.scenes) + 1)] if plan else [],
        "results": results, "music": base(music or ""), "music_name": S.get("music_name", ""),
        "seo": S.seo.model_dump() if S.get("seo") else None,
        "pick": S.get(f"pick_{S.get('seo_run', 0)}", 0)}, files)


def open_project(source: Path):
    """Salin proyek ke ruang kerja sesi ini, lalu pulihkan semuanya."""
    d = project.read(source)
    old, tmp = S.pop("tmp", None), tempfile.TemporaryDirectory(prefix="acc_")
    shutil.copytree(source, tmp.name, dirs_exist_ok=True)
    d = project.read(Path(tmp.name))
    if old:
        old.cleanup()
    for k in ("plan", "results", "media", "preview", "seo", "music", "zip"):
        S.pop(k, None)
    S.tmp, S.media, S.notes = tmp, d["media"], d.get("notes", [])
    for k, v in d["settings"].items():
        if k in CHOICES and v not in CHOICES[k]:
            continue
        if k in RANGES and not (isinstance(v, (int, float)) and RANGES[k][0] <= v <= RANGES[k][1]):
            continue
        if k.startswith("set_"):
            S[k] = v
    S.run = S.get("run", 0) + 1
    if d["plan"]:
        S.plan = d["plan"]
        for i, on in enumerate(d["used"], 1):
            S[f"use_{S.run}_{i}"] = bool(on)
    if d["results"]:
        S.results = d["results"]
    if d["music"]:
        S.music, S.music_name = d["music"], d.get("music_name", "musik")
    if d["seo"]:
        S.seo, S.seo_run = d["seo"], S.get("seo_run", 0) + 1
        if 0 <= d.get("pick", 0) < len(S.seo.titles):
            S[f"pick_{S.seo_run}"] = d.get("pick", 0)


def autosave():
    """Simpan diam-diam setelah langkah penting; kegagalan tidak mengganggu hasil."""
    if ON_SERVER:
        try:
            save_project(project.ROOT / S.setdefault("project_id", project.new_id()))
            project.prune()
        except Exception:
            st.toast("Simpan otomatis gagal. Tekan Simpan semua, lalu unduh file proyeknya.")


def clock(t: float) -> str:
    return datetime.fromtimestamp(t, timezone(timedelta(hours=7))).strftime("%d/%m/%Y %H.%M WIB")


gate()
# Tanpa kata sandi, simpanan di server akan terlihat oleh semua pengunjung.
ON_SERVER = bool(secret("APP_PASSWORD"))

if S.get("pending"):
    kind, value = S.pop("pending")
    try:
        if kind == "server":
            open_project(project.ROOT / value)
            S.project_id = value
        else:
            with tempfile.TemporaryDirectory() as t:
                project.from_zip(value, Path(t))
                open_project(Path(t))
            S.project_id = project.new_id()
        st.toast("Proyek dibuka kembali.")
    except Exception as e:
        show_error(e)
for k, v in DEFAULTS.items():
    S.setdefault(k, v)

# ---------------------------------------------------------------- pengaturan
with st.sidebar:
    st.header("Proyek")
    if st.button("💾 Simpan semua", type="primary"):
        try:
            with st.spinner("Menyimpan"), tempfile.TemporaryDirectory() as t:
                folder = (project.ROOT / S.setdefault("project_id", project.new_id())
                          if ON_SERVER else Path(t) / "proyek")
                save_project(folder)
                wd = S.tmp.name if S.get("tmp") else new_workdir()
                S.zip = (project.to_zip(folder, os.path.join(wd, "proyek.zip")), time.time())
                if ON_SERVER:
                    project.prune()
        except Exception as e:
            show_error(e)
    if S.get("zip") and os.path.exists(S.zip[0]):
        st.success(f"Tersimpan {clock(S.zip[1])}")
        with open(S.zip[0], "rb") as f:
            st.download_button("Unduh file proyek (cadangan)", f.read(),
                               f"proyek-{slug(S.plan.title if S.get('plan') else 'baru')}.zip", "application/zip")
        if os.path.getsize(S.zip[0]) > 290e6:
            st.warning("File proyek ini lebih dari 300 MB, jadi tidak bisa diunggah kembali. "
                       "Unduh juga videonya secara terpisah.")
        st.caption("Simpanan di server bisa hilang saat aplikasi tidur atau diperbarui. "
                   "File proyek di perangkat Anda tetap aman." if ON_SERVER else
                   "Simpan file ini. Simpanan di server hanya aktif bila APP_PASSWORD diisi.")
    with st.expander("Buka proyek tersimpan", expanded=ON_SERVER and "plan" not in S and bool(project.saved())):
        if ON_SERVER:
            for p in project.saved():
                st.markdown(f"**{p['title']}**  \n{clock(p['time'])}")
                a, b = st.columns(2)
                if a.button("Buka", key=f"open_{p['id']}"):
                    S.pending = ("server", p["id"])
                    st.rerun()
                if b.button("Hapus", key=f"del_{p['id']}"):
                    project.delete(p["id"])
                    st.rerun()
        up = st.file_uploader("Dari file proyek (.zip)", type=["zip"], key=f"proj_{S.get('proj_n', 0)}")
        if up and st.button("Buka file proyek"):
            S.pending, S.proj_n = ("zip", up), S.get("proj_n", 0) + 1
            st.rerun()

    st.header("Pengaturan")
    api_key = secret("GEMINI_API_KEY")
    if not api_key:
        api_key = st.text_input("Gemini API key", type="password",
                                help="Buat di aistudio.google.com/apikey. Hanya dipakai selama sesi ini.")

    st.subheader("Naskah")
    lang_label = st.selectbox("Bahasa", list(LANGUAGES), key="set_lang")
    content_type = st.selectbox("Jenis konten", CONTENT_TYPES, key="set_type")

    st.subheader("Voice over")
    gender = st.radio("Suara", list(VOICES), horizontal=True, key="set_gender")
    voices = VOICES[gender]
    voice_name = st.selectbox("Karakter suara", list(voices), key=f"set_voice_{gender}",
                              format_func=lambda v: f"{v} ({voices[v]})")
    tone_label = st.selectbox("Tone", list(TONES), key="set_tone")
    tone_extra = st.text_input("Tone tambahan (opsional)", key="set_tone2",
                               placeholder="mis. berbisik, penuh rasa kagum")
    speed = st.slider("Kecepatan bicara", 0.8, 1.3, step=0.05, key="set_speed")
    tts_model = TTS_MODELS[st.selectbox("Mesin suara", list(TTS_MODELS), key="set_tts")]

    st.subheader("Video")
    ratio = st.radio("Format", ["9:16", "16:9"], horizontal=True, key="set_ratio")
    quality = st.radio("Resolusi", ["720p", "1080p"], horizontal=True, key="set_quality")
    fit_label = st.radio("Jika ukuran tidak pas", ["Latar blur", "Potong penuh"], horizontal=True, key="set_fit")
    effect = TRANSITIONS[st.selectbox("Transisi antaradegan", list(TRANSITIONS), key="set_trans",
                                      help="Berlaku untuk menu Gabung jadi 1 video.")]
    trans_sec = st.slider("Lama transisi (detik)", 0.3, 1.2, step=0.1, key="set_trsec") if effect else 0.0
    subtitles = st.checkbox("Tampilkan subtitle", key="set_subs")
    image_seconds = st.slider("Target durasi per gambar (detik)", 3, 12, key="set_imgsec")
    auto_fit = st.checkbox("Ringkas naskah otomatis bila melebihi durasi klip", key="set_autofit")

language, rate = LANGUAGES[lang_label]
style = ", ".join(x for x in (TONES[tone_label], tone_extra.strip()) if x)

# ---------------------------------------------------------------- langkah 1
st.title("🎬 AI Content Creator")
mode = st.segmented_control("Menu", [JOIN, SPLIT], key="set_mode", label_visibility="collapsed") or JOIN
st.caption("Semua gambar dan video dirangkai menjadi satu video utuh." if mode == JOIN else
           "Setiap adegan menjadi file video sendiri, bisa diunduh satu per satu atau sekaligus (ZIP).")

st.subheader("1. Unggah gambar atau video")
layout = st.radio("Susunan", [FIVE, FREE], horizontal=True, key="set_layout")
TYPES = sorted(IMAGE_EXT | VIDEO_EXT)
if layout == FIVE:
    st.caption("Isi 1 sampai 5 bagian, satu file per bagian. Satu bagian menjadi satu adegan, "
               "dan bagian yang kosong dilewati.")
    items = []
    for i, (part, hint, job) in enumerate(PARTS, 1):
        with st.container(border=True):
            left, right = st.columns([3, 2])
            f = left.file_uploader(f"**{i}. {part}**: {hint}", type=TYPES, key=f"part_{i}")
            note = right.text_input("Catatan (opsional)", key=f"set_note_{i}", max_chars=300,
                                    placeholder="Hal yang harus disebut")
        if f:
            items.append((f, {"label": part, "slot": i, "role": job, "note": note.strip()}))
else:
    items = [(f, {}) for f in st.file_uploader(
        "Urutan unggahan menjadi urutan adegan", accept_multiple_files=True, type=TYPES) or []]
brief = st.text_area("Arahan untuk AI (opsional)", height=80, key="set_brief",
                     placeholder="Nama produk, target penonton, pesan utama, ajakan di akhir...")

reuse = not items and bool(S.get("media"))
if reuse:
    st.caption("Memakai file dari proyek ini: " + ", ".join(m["name"] for m in S.media) +
               ". Unggah file baru bila ingin menggantinya.")
if st.button("Analisis dan buat naskah", type="primary", disabled=not (items or reuse)):
    if not api_key:
        st.error("Isi Gemini API key di bilah samping terlebih dahulu.")
        st.stop()
    if sum(f.name.rsplit(".", 1)[-1].lower() in VIDEO_EXT for f, _ in items) > MAX_VIDEOS:
        st.error(f"Maksimal {MAX_VIDEOS} video sekali proses. Kurangi videonya, atau kerjakan per bagian.")
        st.stop()
    kept = S.media if reuse else []
    for m in kept:
        if m.get("slot"):
            m["note"] = S.get(f"set_note_{m['slot']}", "").strip()
    for k in ("plan", "results", "preview", "seo", "zip", "project_id") + (() if reuse else ("media", "music")):
        S.pop(k, None)
    try:
        with st.status("AI sedang bekerja...", expanded=True) as status:
            wd, media = (S.tmp.name if reuse else new_workdir()), list(kept)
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
        autosave()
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
if music:
    S.music_name = music.name
    S.music = os.path.join(S.tmp.name, "music." + music.name.rsplit(".", 1)[-1].lower())
    with open(S.music, "wb") as f:
        f.write(music.getbuffer())
elif S.get("music"):
    st.caption(f"Memakai musik tersimpan: {S.music_name}")
    if st.button("Hapus musik"):
        S.pop("music")
        st.rerun()
music_vol = st.slider("Volume musik", 0.05, 0.6, step=0.05, key="set_mvol") if S.get("music") else 0.0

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
        smooth = trans_sec if mode == JOIN and effect and len(edited) > 1 else 0.0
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
                subtitles=subtitles, image_seconds=image_seconds, speed=speed,
                overlap=smooth if n < len(edited) - 1 else 0.0)
            if r["frozen"] > 0.3:
                note += f" Gambar terakhir ditahan {r['frozen']:.1f} detik agar suara selesai."
            r.update(idx=i, part=m.get("label", ""), text=text, visual=sc.visual, note=note.strip())
            scenes.append(r)

        bar.progress(0.95, "Menyelesaikan")
        music_path = S.get("music")
        final = None
        if mode == JOIN:
            paths, joined = [s["path"] for s in scenes], os.path.join(wd, "gabungan.mp4")
            if smooth:
                bar.progress(0.95, "Menghaluskan transisi")
                final = video.join_smooth(paths, joined, wd, smooth, effect)
            else:
                final = video.join(paths, joined, wd)
            if music_path:
                final = video.add_music(final, music_path, music_vol, os.path.join(wd, "final.mp4"))
        elif music_path:
            for s in scenes:
                s["path"] = video.add_music(s["path"], music_path, music_vol,
                                            s["path"].replace(".mp4", "_musik.mp4"))
        S.results = {"mode": mode, "scenes": scenes, "final": final, "title": title,
                     "overlap": smooth}
        autosave()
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
        offset += s["duration"] - (R.get("overlap", 0.0) if s is not R["scenes"][-1] else 0.0)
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
    platform = a.selectbox("Platform", list(seo.PLATFORMS), key="set_platform")
    audience = b.selectbox("Target penonton", seo.AUDIENCES, key="set_audience")
    pattern = a.selectbox("Pola judul", CHOICES["set_title_pattern"], key="set_title_pattern")
    title_lang = b.selectbox("Bahasa judul", CHOICES["set_title_lang"], key="set_title_lang")
    if pattern != AUTO_PATTERN:
        st.caption(f"Contoh gaya: {TITLE_PATTERNS[pattern][1]}")
    details = st.text_input("Detail produk untuk judul (opsional)", key="set_title_details", max_chars=200,
                            placeholder="mis. Hot Wheels, Toyota Supra MK4, skala 1/64, custom",
                            help="Merek, model, dan skala hanya disebut bila ada di sini, di arahan, atau di video.")
    emoji = st.checkbox("Pakai emoji di judul", key="set_title_emoji")
    if st.button("Buat ulang judul" if S.get("seo") else "Buat judul", type="primary"):
        try:
            with st.spinner("AI menyusun judul..."):
                S.seo = seo.generate(
                    agent.make_client(api_key), [(s["visual"], s["text"]) for s in R["scenes"]],
                    language=language, platform=platform, audience=audience,
                    content_type=content_type, brief=brief.strip(), seconds=offset,
                    pattern=pattern, details=details.strip(), emoji=emoji,
                    title_language="" if title_lang == SAME_LANG else LANGUAGES[title_lang][0])
                S.seo_run = S.get("seo_run", 0) + 1
            autosave()
        except Exception as e:
            show_error(e)

    if S.get("seo"):
        T = S.seo
        pick = st.radio(
            "Pilih judul", range(len(T.titles)), key=f"pick_{S.seo_run}",
            format_func=lambda i: T.titles[i].title,
            captions=[(f"Pola {t.pattern} · " if t.pattern else "") +
                      f"Potensi iklan {t.ad_potential}, daya klik {t.click_appeal} "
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
