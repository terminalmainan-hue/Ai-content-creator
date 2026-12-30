"""Simpan dan buka kembali satu proyek: pengaturan, file asli, naskah, video, judul."""
import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

from .agent import AgentError, Plan
from .seo import Seo

ROOT = Path.home() / ".ai_content_creator" / "projects"
KEEP = 5                   # jumlah proyek yang disimpan di server
MAX_UNPACKED = 1_500_000_000
_SAFE = re.compile(r"[\w.-]{1,120}")


def write(folder: Path, data: dict, files: list[str]):
    """Tulis ke folder sementara dulu, supaya simpanan lama tidak rusak bila gagal."""
    tmp = folder.with_name(folder.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        for f in dict.fromkeys(files):
            shutil.copy2(f, tmp / os.path.basename(f))
        (tmp / "project.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        shutil.rmtree(folder, ignore_errors=True)
        tmp.rename(folder)
    except OSError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise AgentError(f"Proyek gagal disimpan: {e}") from e


def to_zip(folder: Path, out: str) -> str:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for f in sorted(folder.iterdir()):
            z.write(f, f.name)
    return out


def from_zip(file, folder: Path):
    try:
        with zipfile.ZipFile(file) as z:
            infos = z.infolist()
            if sum(i.file_size for i in infos) > MAX_UNPACKED:
                raise AgentError("File proyek terlalu besar.")
            if not all(_SAFE.fullmatch(i.filename) and not i.filename.startswith(".") for i in infos):
                raise AgentError("Ini bukan file proyek dari aplikasi ini.")
            z.extractall(folder)
    except zipfile.BadZipFile as e:
        raise AgentError("File proyek rusak atau bukan ZIP.") from e


def read(folder: Path) -> dict:
    """Baca dan periksa isi proyek; semua path dijadikan path di dalam folder."""
    folder = Path(folder)

    def local(name):
        if not name:
            return None
        if not _SAFE.fullmatch(name) or not (folder / name).is_file():
            raise AgentError(f"File {name} tidak ada di dalam proyek.")
        return str(folder / name)

    try:
        d = json.loads((folder / "project.json").read_text(encoding="utf-8"))
        d["plan"] = Plan.model_validate(d["plan"]) if d.get("plan") else None
        d["seo"] = Seo.model_validate(d["seo"]) if d.get("seo") else None
        for m in d["media"]:
            m["path"] = local(m["path"])
        if d["plan"] and not all(1 <= s.media_index <= len(d["media"]) for s in d["plan"].scenes):
            raise AgentError("Isi file proyek tidak lengkap.")
        if d.get("results"):
            for s in d["results"]["scenes"]:
                s["path"] = local(s["path"])
            d["results"]["final"] = local(d["results"]["final"])
        d["music"] = local(d.get("music"))
        return d
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise AgentError("File proyek tidak bisa dibaca.") from e


def saved() -> list[dict]:
    """Daftar proyek di server, terbaru dulu."""
    out = []
    for f in ROOT.glob("*/project.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            out.append({"id": f.parent.name, "title": d.get("title") or "Tanpa judul", "time": d["time"]})
        except (OSError, ValueError, KeyError):
            continue
    return sorted(out, key=lambda p: -p["time"])


def prune():
    for p in saved()[KEEP:]:
        delete(p["id"])


def delete(pid: str):
    if _SAFE.fullmatch(pid):
        shutil.rmtree(ROOT / pid, ignore_errors=True)


def new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + f"-{os.urandom(2).hex()}"
