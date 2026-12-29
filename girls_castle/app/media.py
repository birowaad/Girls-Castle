"""Checking and preparing course media before it is stored.

- Every file is checked by its first bytes, not only its name (a renamed .exe is refused).
- Voice notes from Telegram (.ogg / .opus) are converted to .m4a so they also play on iPhones.
- MP4/MOV videos are rewritten with the index at the front ("faststart") so they start playing at once.
- PDFs are turned into page pictures, so members read them inside the platform on any phone.
- Pictures are re-encoded (this also removes location data hidden in photos).
"""
import os
import re
import secrets
import subprocess

from flask import current_app

EXTENSIONS = {
    "video": {"mp4", "m4v", "mov", "webm"},
    "audio": {"mp3", "m4a", "aac", "ogg", "oga", "opus", "wav"},
    "pdf": {"pdf"},
    "image": {"jpg", "jpeg", "png", "webp"},
    "doc": {"docx", "pptx", "xlsx", "txt"},
}
MIME = {
    "mp4": "video/mp4", "m4v": "video/mp4", "mov": "video/quicktime", "webm": "video/webm",
    "mp3": "audio/mpeg", "m4a": "audio/mp4", "aac": "audio/aac", "ogg": "audio/ogg", "oga": "audio/ogg",
    "opus": "audio/ogg", "wav": "audio/wav", "pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "png": "image/png", "webp": "image/webp", "txt": "text/plain; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class MediaError(ValueError):
    """Raised with a translation key the admin sees."""


def split_name(filename):
    name = os.path.basename((filename or "").replace("\\", "/")).strip()
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return name[:200], ext


def kind_for(filename):
    _, ext = split_name(filename)
    for kind, exts in EXTENSIONS.items():
        if ext in exts:
            return kind, ext
    raise MediaError("media.bad_type")


def new_key(ext):
    return f"{secrets.token_hex(16)}.{ext}"


def sniff_ok(path, ext):
    """True when the file's first bytes match what its extension promises."""
    with open(path, "rb") as fh:
        head = fh.read(64)
    if len(head) < 4:
        return False
    if ext == "pdf":
        return head.startswith(b"%PDF")
    if ext in ("jpg", "jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext == "wav":
        return head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    if ext in ("mp4", "m4v", "m4a", "mov"):
        return head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot")
    if ext == "webm":
        return head.startswith(b"\x1a\x45\xdf\xa3")
    if ext in ("ogg", "oga", "opus"):
        return head.startswith(b"OggS")
    if ext == "mp3":
        return head.startswith(b"ID3") or (head[0] == 0xFF and head[1] & 0xE0 == 0xE0)
    if ext == "aac":
        return head[0] == 0xFF and head[1] & 0xF6 == 0xF0
    if ext in ("docx", "pptx", "xlsx"):
        return head.startswith(b"PK\x03\x04")
    if ext == "txt":
        try:
            with open(path, "rb") as fh:
                fh.read(4096).decode("utf-8")
            return b"\x00" not in head
        except UnicodeDecodeError:
            return False
    return False


def _ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 — conversion is a bonus; the original still works on most phones
        return None


def _run(args, timeout=900):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False)


def probe_duration(path):
    exe = _ffmpeg()
    if not exe:
        return None
    out = _run([exe, "-hide_banner", "-i", path], timeout=60).stderr.decode("utf-8", "ignore")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+)", out)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else None


def _convert_audio(src, bitrate="64k"):
    exe = _ffmpeg()
    if not exe:
        return None
    out = src + ".m4a"
    r = _run([exe, "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-vn", "-ac", "1", "-c:a", "aac",
              "-b:a", bitrate, "-movflags", "+faststart", out])
    if r.returncode != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
        _rm(out)
        return None
    return out


def _faststart(src):
    exe = _ffmpeg()
    if not exe:
        return None
    out = src + ".fs.mp4"
    r = _run([exe, "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-map", "0", "-c", "copy",
              "-movflags", "+faststart", out])
    if r.returncode != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
        _rm(out)
        return None
    return out


def _rm(path):
    try:
        os.remove(path)
    except (FileNotFoundError, TypeError):
        pass


def _image(src):
    from PIL import Image, ImageOps
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGB")
        im.thumbnail((1800, 1800))
        out = src + ".webp"
        im.save(out, "WEBP", quality=82, method=4)
    return out


def _pdf_pages(src, max_pages, width=1240, texts=None):
    """Render each page to a WEBP picture. Returns the list of temporary page files.
    When `texts` is a list, each page's text is appended to it (the readable version for screen readers)."""
    import pypdfium2 as pdfium
    pages = []
    pdf = pdfium.PdfDocument(src)
    try:
        if len(pdf) == 0:
            raise MediaError("media.pdf_empty")
        if len(pdf) > max_pages:
            raise MediaError("media.pdf_too_long")
        for i in range(len(pdf)):
            page = pdf[i]
            scale = width / page.get_width()
            img = page.render(scale=scale).to_pil().convert("RGB")
            out = f"{src}.p{i + 1}.webp"
            img.save(out, "WEBP", quality=78, method=4)
            pages.append(out)
            if texts is not None:
                try:
                    tp = page.get_textpage()
                    texts.append(tp.get_text_range().replace("\r\n", "\n").replace("\r", "\n").strip())
                    tp.close()
                except Exception:  # noqa: BLE001  (a page without a text layer, e.g. a scan)
                    texts.append("")
            page.close()
    except MediaError:
        for p in pages:
            _rm(p)
        raise
    except Exception:  # noqa: BLE001
        for p in pages:
            _rm(p)
        raise MediaError("media.pdf_broken")
    finally:
        pdf.close()
    return pages


def pdf_text(texts, limit=200_000):
    """Join the pages' text with a page heading each; empty when the PDF has no text layer (scanned pages)."""
    if not any(texts):
        return ""
    parts = [f"— {n} —\n{tx}" for n, tx in enumerate(texts, start=1) if tx]
    return "\n\n".join(parts)[:limit]


def prepare(path, filename, max_pages=None, page_width=1240):
    """Check and convert an uploaded file. Returns dict(path, ext, kind, mime, duration, pages=[paths]).
    Book Club PDFs pass a higher max_pages and a smaller page_width (lighter pages for slow networks)."""
    kind, ext = kind_for(filename)
    if not sniff_ok(path, ext):
        raise MediaError("media.bad_content")
    res = {"path": path, "ext": ext, "kind": kind, "mime": MIME[ext], "duration": None, "pages": []}
    if kind == "audio":
        if ext not in ("mp3", "m4a", "aac"):
            conv = _convert_audio(path)
            if conv:
                _rm(path)
                res.update(path=conv, ext="m4a", mime=MIME["m4a"])
        res["duration"] = probe_duration(res["path"])
    elif kind == "video":
        if ext in ("mp4", "m4v", "mov"):
            fs = _faststart(path)
            if fs:
                _rm(path)
                res.update(path=fs, ext="mp4", mime=MIME["mp4"])
        res["duration"] = probe_duration(res["path"])
    elif kind == "image":
        try:
            out = _image(path)
        except Exception:  # noqa: BLE001
            raise MediaError("media.bad_content")
        _rm(path)
        res.update(path=out, ext="webp", mime=MIME["webp"])
    elif kind == "pdf":
        texts = []
        res["pages"] = _pdf_pages(path, max_pages or current_app.config.get("MEDIA_PDF_MAX_PAGES", 200),
                                  width=page_width, texts=texts)
        res["text"] = pdf_text(texts)
    return res


def store_prepared(lf, prepared, storage):
    """Put a prepared file (and its PDF pages) into storage and fill in the LessonFile row (a lesson's or a book's)."""
    key = new_key(prepared["ext"])
    size = os.path.getsize(prepared["path"])
    lf.kind, lf.mime, lf.size = prepared["kind"], prepared["mime"], size
    lf.duration = prepared["duration"]
    lf.storage, lf.key = storage.name, key
    stored = []
    try:
        for n, page in enumerate(prepared["pages"], start=1):
            storage.put_file(page, lf.page_key(n), "image/webp")
            stored.append(lf.page_key(n))
        storage.put_file(prepared["path"], key, prepared["mime"])
    except Exception:
        for k in stored:
            storage.delete(k)
        for p in prepared["pages"]:
            _rm(p)
        _rm(prepared["path"])
        lf.storage = lf.key = None
        raise MediaError("media.store_failed")
    lf.pages = len(prepared["pages"])
    if prepared.get("text"):
        lf.text = prepared["text"]
    lf.status, lf.error = "ready", None
    return lf
