"""Where course media lives: the server disk (default) or Cloudflare R2 (S3-compatible).

Object names are random hex chosen by the platform, never taken from user input, and members never get a
permanent address: local files are streamed through a permission-checked route, R2 files through a short-lived
signed link created after the same checks."""
import os
import re
import shutil

from flask import current_app, send_file, redirect

KEY_RE = re.compile(r"^[a-f0-9]{32}\.[a-z0-9]{2,5}(\.p\d{1,4}\.webp)?$")


def _check(key):
    if not key or not KEY_RE.match(key):
        raise ValueError("bad storage key")
    return key


class LocalStorage:
    name = "local"

    def __init__(self, root):
        self.root = root

    def path(self, key):
        return os.path.join(self.root, _check(key))

    def put_file(self, src, key, mime):
        os.makedirs(self.root, exist_ok=True)
        shutil.move(src, self.path(key))

    def put_bytes(self, data, key, mime):
        os.makedirs(self.root, exist_ok=True)
        tmp = self.path(key) + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, self.path(key))

    def read(self, key):
        with open(self.path(key), "rb") as fh:
            return fh.read()

    def delete(self, key):
        try:
            os.remove(self.path(key))
        except (FileNotFoundError, ValueError):
            pass

    def exists(self, key):
        return os.path.exists(self.path(key))

    def serve(self, key, mime, download_name=None, as_attachment=False):
        path = self.path(key)
        if not os.path.exists(path):
            from flask import abort
            abort(404)
        # conditional=True answers Range requests (206), so videos can seek and Safari can play them
        return send_file(path, mimetype=mime, conditional=True, as_attachment=as_attachment,
                         download_name=download_name, max_age=0)

    def free_bytes(self):
        os.makedirs(self.root, exist_ok=True)
        return shutil.disk_usage(self.root).free


class R2Storage:
    name = "r2"

    def __init__(self, cfg):
        import boto3
        from botocore.config import Config as BotoConfig
        endpoint = cfg.get("R2_ENDPOINT") or f"https://{cfg['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com"
        self.bucket = cfg["R2_BUCKET"]
        self.minutes = cfg.get("MEDIA_LINK_MINUTES", 180)
        self.client = boto3.client("s3", endpoint_url=endpoint, region_name="auto",
                                   aws_access_key_id=cfg["R2_ACCESS_KEY_ID"],
                                   aws_secret_access_key=cfg["R2_SECRET_ACCESS_KEY"],
                                   config=BotoConfig(signature_version="s3v4", retries={"max_attempts": 4}))

    def put_file(self, src, key, mime):
        # upload_file switches to multipart for big videos and retries failed parts
        self.client.upload_file(src, self.bucket, _check(key), ExtraArgs={"ContentType": mime})
        os.remove(src)

    def put_bytes(self, data, key, mime):
        self.client.put_object(Bucket=self.bucket, Key=_check(key), Body=data, ContentType=mime)

    def read(self, key):
        return self.client.get_object(Bucket=self.bucket, Key=_check(key))["Body"].read()

    def delete(self, key):
        try:
            self.client.delete_object(Bucket=self.bucket, Key=_check(key))
        except Exception:  # noqa: BLE001 — a failed clean-up must not break the page
            current_app.logger.warning("R2 delete failed for %s", key)

    def exists(self, key):
        try:
            self.client.head_object(Bucket=self.bucket, Key=_check(key))
            return True
        except Exception:  # noqa: BLE001
            return False

    def signed_url(self, key, mime, download_name=None, as_attachment=False):
        disp = "attachment" if as_attachment else "inline"
        if download_name:
            from urllib.parse import quote
            disp += f"; filename*=UTF-8''{quote(download_name)}"
        return self.client.generate_presigned_url(
            "get_object", ExpiresIn=self.minutes * 60,
            Params={"Bucket": self.bucket, "Key": _check(key), "ResponseContentType": mime,
                    "ResponseContentDisposition": disp, "ResponseCacheControl": "private, max-age=3600"})

    def serve(self, key, mime, download_name=None, as_attachment=False):
        return redirect(self.signed_url(key, mime, download_name, as_attachment), code=302)

    def free_bytes(self):
        return None  # R2 has no fixed size


def r2_configured(cfg=None):
    cfg = cfg or current_app.config
    return all(cfg.get(k) for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")) \
        or bool(cfg.get("R2_ENDPOINT") and cfg.get("R2_BUCKET") and cfg.get("R2_ACCESS_KEY_ID"))


_r2_cache = {}


def get_storage(name=None):
    """The backend for new uploads (name=None) or for a file already stored with `name`."""
    cfg = current_app.config
    if name is None:
        name = "r2" if r2_configured(cfg) else "local"
    if name == "r2":
        cache_key = (cfg.get("R2_ENDPOINT"), cfg.get("R2_ACCOUNT_ID"), cfg.get("R2_BUCKET"))
        if cache_key not in _r2_cache:
            _r2_cache[cache_key] = R2Storage(cfg)
        return _r2_cache[cache_key]
    return LocalStorage(os.path.join(cfg["UPLOAD_FOLDER"], "course"))


def collect_keys(files):
    """Read the stored object names before the rows are deleted: [(backend, [keys])]."""
    return [(f.storage, f.all_keys()) for f in files if f.storage and f.key]


def delete_keys(collected):
    """Remove stored objects (originals and PDF page images) once the database change is committed."""
    for backend, keys in collected:
        store = get_storage(backend)
        for k in keys:
            store.delete(k)
