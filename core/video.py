"""Perakitan video dengan ffmpeg: format, gerak kamera, suara, teks, gabung."""
import json
import os
import re
import subprocess

from PIL import Image, ImageOps

FPS = 30
LEAD = 0.15        # jeda sebelum suara mulai
TAIL = 0.35        # jeda setelah suara selesai
MAX_TEMPO = 1.15   # percepatan suara maksimum yang masih natural
MAX_SLOW = 1.25    # perlambatan klip maksimum sebelum gambar dibekukan


class VideoError(Exception):
    pass


def _run(args, cwd=None) -> str:
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if p.returncode:
        raise VideoError(p.stderr.strip()[-600:])
    return p.stdout


def _ffmpeg(*args, cwd=None):
    _run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *map(str, args)], cwd)


def duration(path: str) -> float:
    out = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path])
    try:
        return float(json.loads(out)["format"]["duration"])
    except (KeyError, ValueError):
        raise VideoError(f"Durasi {os.path.basename(path)} tidak terbaca.")


def make_proxy(path: str) -> str:
    """Salinan kecil tanpa suara untuk dianalisis AI: unggahan jadi cepat."""
    out = path + ".proxy.mp4"
    _ffmpeg("-i", path, "-an", "-vf", "scale='min(640,iw)':-2,fps=10", "-c:v", "libx264",
            "-preset", "veryfast", "-crf", 30, "-pix_fmt", "yuv420p", out)
    return out


def clean_text(text: str) -> str:
    """Buang penanda suara seperti <short pause> dari subtitle."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", text)).strip()


def _chunks(text: str, width: int) -> list[str]:
    text = clean_text(text)
    if len(text.split()) <= 2 and len(text) > width:  # bahasa tanpa spasi
        return [text[i:i + width // 2] for i in range(0, len(text), width // 2)]
    out, line = [], ""
    for w in text.split():
        if line and len(line) + len(w) + 1 > width:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
        if line and line[-1] in ".!?":
            out.append(line)
            line = ""
    return out + ([line] if line else [])


def cues(text: str, start: float, length: float, width: int) -> list[tuple]:
    parts = _chunks(text, width)
    total = sum(map(len, parts)) or 1
    out, t = [], start
    for p in parts:
        d = length * len(p) / total
        out.append((t, t + d, p))
        t += d
    return out


def _stamp(t: float, sep: str, digits: int) -> str:
    unit = 10**digits
    n = round(t * unit)
    h, n = divmod(n, 3600 * unit)
    m, n = divmod(n, 60 * unit)
    s, f = divmod(n, unit)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{f:0{digits}d}"


def srt(items: list[tuple]) -> str:
    return "\n".join(f"{i}\n{_stamp(a, ',', 3)} --> {_stamp(b, ',', 3)}\n{t}\n"
                     for i, (a, b, t) in enumerate(items, 1))


def _write_ass(items, path, w, h):
    size = int(min(w, h) * 0.062)
    margin = int(h * (0.2 if h > w else 0.08))  # hindari tombol TikTok/Reels
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
Style: D,DejaVu Sans,{size},&H00FFFFFF,&H00000000,&H80000000,-1,1,{max(2, size // 12)},1,2,{w // 14},{w // 14},{margin}

[Events]
Format: Layer, Start, End, Style, Text
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(head)
        for a, b, t in items:
            t = t.replace("\\", "/").replace("{", "(").replace("}", ")")
            f.write(f"Dialogue: 0,{_stamp(a, '.', 2)[1:]},{_stamp(b, '.', 2)[1:]},D,{t}\n")


def _frame_filter(w, h, fit) -> str:
    if fit == "crop":
        return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
    return (f"split[a][b];[a]scale={w // 4}:{h // 4}:force_original_aspect_ratio=increase,"
            f"crop={w // 4}:{h // 4},boxblur=8:2,scale={w}:{h},eq=brightness=-0.12[bg];"
            f"[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1")


def render_scene(*, idx, kind, path, start, end, audio, narration, workdir, size, fit,
                 subtitles, image_seconds, speed=1.0, overlap=0.0) -> dict:
    """Render satu adegan. Panjang akhir mengikuti suara, klip, dan batas natural.

    overlap: lama transisi ke adegan berikutnya. Adegan diperpanjang sebesar itu
    supaya narasi selesai sebelum transisi dan tidak bertumpuk.
    """
    tail = TAIL + overlap
    w, h = size
    voice = duration(audio) if audio else 0.0
    tempo = speed
    if kind == "image":
        total = max(voice / tempo + LEAD + tail, 2.0) if audio else image_seconds + overlap
        slow = 1.0
    else:
        clip = max(end - start, 0.2)
        room = max(clip - LEAD - TAIL, 0.2)
        if audio and voice / tempo > room:
            tempo = min(max(voice / room, speed), max(MAX_TEMPO, speed))
        need = voice / tempo + LEAD + tail if audio else clip
        total = max(clip, need)
        slow = min(total / clip, MAX_SLOW)
    frames = max(1, round(total * FPS))
    total = frames / FPS
    spoken = voice / tempo

    items = cues(narration, LEAD, spoken, 24 if h > w else 42) if audio else []
    chain = [_frame_filter(w, h, fit)]
    if kind == "image":
        still = os.path.join(workdir, f"still_{idx}.png")
        img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        img.thumbnail((2400, 2400))
        img.save(still)
        inputs = ["-i", still]
        # Perbesar dulu supaya zoom halus, lalu zoom masuk/keluar bergantian.
        z = f"1+0.10*on/{frames}" if idx % 2 else f"1.10-0.10*on/{frames}"
        chain.append(f"scale={w * 2}:{h * 2},zoompan=z='{z}':x='iw/2-(iw/zoom/2)':"
                     f"y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps={FPS}")
    else:
        inputs = ["-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", path]
        chain.append(f"setpts={slow:.5f}*(PTS-STARTPTS),fps={FPS},"
                     f"tpad=stop_mode=clone:stop_duration={total:.3f}")
    if subtitles and items:
        _write_ass(items, os.path.join(workdir, f"sub_{idx}.ass"), w, h)
        chain.append(f"subtitles=sub_{idx}.ass")
    chain.append("format=yuv420p")

    if audio:
        inputs += ["-i", audio]
        af = f"[1:a]atempo={tempo:.4f},adelay={int(LEAD * 1000)}:all=1,apad"
    else:
        inputs += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        af = "[1:a]anull"
    out = f"adegan_{idx:02d}.mp4"
    _ffmpeg(*inputs, "-filter_complex", f"[0:v]{','.join(chain)}[v];{af}[a]",
            "-map", "[v]", "-map", "[a]", "-frames:v", frames, "-t", f"{total:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", 20, "-r", FPS,
            "-c:a", "aac", "-b:a", "160k", "-ar", 48000, "-ac", 2,
            "-movflags", "+faststart", out, cwd=workdir)
    return {"path": os.path.join(workdir, out), "duration": total, "cues": items,
            "frozen": max(0.0, total - overlap - (end - start) * slow) if kind == "video" else 0.0}


def join(paths: list[str], out: str, workdir: str) -> str:
    with open(os.path.join(workdir, "list.txt"), "w") as f:
        f.writelines(f"file '{os.path.basename(p)}'\n" for p in paths)
    _ffmpeg("-f", "concat", "-safe", 0, "-i", "list.txt", "-c", "copy",
            "-movflags", "+faststart", out, cwd=workdir)
    return out


def join_smooth(paths: list[str], out: str, workdir: str, seconds: float, effect: str) -> str:
    """Gabung dengan transisi. Adegan disambung satu per satu supaya hemat memori."""
    current = paths[0]
    for i, nxt in enumerate(paths[1:], 1):
        at = max(0.0, duration(current) - seconds)
        step = os.path.join(workdir, f"gabung_{i % 2}.mp4") if i < len(paths) - 1 else out
        _ffmpeg("-i", current, "-i", nxt, "-filter_complex",
                f"[0:v]settb=AVTB,fps={FPS}[a];[1:v]settb=AVTB,fps={FPS}[b];"
                f"[a][b]xfade=transition={effect}:duration={seconds:.3f}:offset={at:.3f},format=yuv420p[v];"
                f"[0:a][1:a]acrossfade=d={seconds:.3f}:c1=tri:c2=tri[s]",
                "-map", "[v]", "-map", "[s]", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", 20 if step == out else 14, "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", step)
        current = step
    return out


def add_music(src: str, music: str, volume: float, out: str) -> str:
    """Musik diputar berulang dan mengecil otomatis saat narator bicara."""
    d = duration(src)
    _ffmpeg("-i", src, "-stream_loop", -1, "-i", music, "-filter_complex",
            f"[0:a]asplit[v1][v2];[1:a]aresample=48000,volume={volume:.2f},"
            f"afade=t=in:d=0.8[m];"
            f"[m][v1]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[d];"
            f"[v2][d]amix=inputs=2:duration=first:normalize=0,"
            f"afade=t=out:st={max(0, d - 1.5):.2f}:d=1.5,alimiter=limit=0.95[a]",
            "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-t", f"{d:.3f}", "-movflags", "+faststart", out)
    return out
