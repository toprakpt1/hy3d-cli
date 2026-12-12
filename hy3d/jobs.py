from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from .api import Client, Work, collect_urls, slugify
from .config import BASE_URL, STATE_FILE
from .errors import ApiError

_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/158.0.0.0 Safari/537.36"
)

Echo = Callable[[str], None]


def run_hook(template: str, *, name: str, path: Path, echo: Echo = print) -> None:
    """Run a post-download command, e.g. the PSX converter.

    ``{name}``, ``{file}`` and ``{dir}`` are substituted; the same values are
    also exported as ``HY3D_NAME`` / ``HY3D_FILE`` / ``HY3D_DIR``.
    """
    command = (
        template.replace("{name}", name)
        .replace("{file}", str(path))
        .replace("{dir}", str(path.parent))
    )
    echo(f"post-convert: {command}")
    env = {
        **os.environ,
        "HY3D_NAME": name,
        "HY3D_FILE": str(path),
        "HY3D_DIR": str(path.parent),
    }
    result = subprocess.run(command, shell=True, env=env, check=False)
    if result.returncode != 0:
        raise ApiError(f"post-convert exited {result.returncode}: {command}")


# --------------------------------------------------------------------------- #
# Local ledger (so batch runs resume and `jobs` remembers names)
# --------------------------------------------------------------------------- #
def load_state() -> dict[str, Any]:
    if not STATE_FILE.exists():
        return {"jobs": {}}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"jobs": {}}
    data.setdefault("jobs", {})
    return data


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE_FILE)


def record_job(name: str, **fields: Any) -> None:
    state = load_state()
    job = state["jobs"].setdefault(name, {})
    job.update({k: v for k, v in fields.items() if v is not None})
    save_state(state)


def get_job(name: str) -> dict[str, Any] | None:
    return load_state()["jobs"].get(name)


def find_by_works_id(works_id: str) -> tuple[str, dict[str, Any]] | None:
    for name, job in load_state()["jobs"].items():
        if works_id in {job.get("geo_id"), job.get("texture_id"), job.get("rig_id"), job.get("anim_id"), job.get("id")}:
            return name, job
    return None


def resolve_work(client: Client, value: str) -> Work:
    """Accept a worksId, or a name recorded in the local ledger."""
    if "-" in value and len(value) > 30:
        return client.work(value)
    job = get_job(value)
    if job:
        for key in ("anim_id", "rig_id", "geo_id", "texture_id", "id"):
            if job.get(key):
                return client.work(str(job[key]))
    raise ApiError(f"unknown work or job name: {value}")


# --------------------------------------------------------------------------- #
# Waiting
# --------------------------------------------------------------------------- #
def wait_for(
    client: Client,
    works_id: str,
    *,
    timeout_s: float = 3600,
    interval_s: float = 5.0,
    echo: Echo = print,
) -> Work:
    started = time.time()
    last: tuple[Any, ...] | None = None
    while True:
        work = client.work(works_id)
        files = tuple(sorted(work.urls()))
        marker = (work.status, files, bool(work.error))
        if marker != last:
            elapsed = time.time() - started
            echo(f"[{elapsed:4.0f}s] {work.status_name:<7} files={', '.join(files) or '-'}")
            last = marker
        if work.status == 2:
            if work.error:
                raise ApiError(f"work {works_id} finished with error: {work.error}")
            return work
        if work.status not in (0, 1):
            raise ApiError(f"work {works_id} failed: {work.error or work.status_name}")
        if time.time() - started > timeout_s:
            raise ApiError(f"timed out after {timeout_s:.0f}s waiting for {works_id}")
        time.sleep(interval_s)


# --------------------------------------------------------------------------- #
# Download
# --------------------------------------------------------------------------- #
def download_url(url: str, dest: Path, *, referer: str = BASE_URL, echo: Echo = print) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = Request(url, headers={"User-Agent": _USER_AGENT, "Referer": referer})
    with urlopen(request, timeout=120) as response, dest.open("wb") as handle:
        shutil.copyfileobj(response, handle)
    size = dest.stat().st_size
    echo(f"saved {dest}  ({size / 1_048_576:.2f} MB)")
    return dest


def pick_url(work: Work, fmt: str) -> str:
    return work.file_url(fmt)


def download_work(
    work: Work,
    out_dir: Path,
    *,
    fmt: str = "fbx",
    name: str | None = None,
    echo: Echo = print,
) -> Path:
    url = pick_url(work, fmt)
    stem = name or slugify(work.prompt) or work.id
    extension = fmt if fmt.startswith(".") else f".{fmt}"
    dest = out_dir / f"{stem}{extension}"
    return download_url(url, dest, echo=echo)


def download_textures(
    work: Work,
    out_dir: Path,
    *,
    name: str | None = None,
    echo: Echo = print,
) -> dict[str, Path]:
    """Save the texture images attached to a texture-painting work."""
    if "texturePaintingRsp" not in work.model_info:
        return {}
    images = collect_urls(work.model_info, (".png", ".jpg", ".jpeg", ".webp"))
    stem = name or slugify(work.prompt) or work.id
    saved: dict[str, Path] = {}
    for index, (key, url) in enumerate(sorted(images.items())):
        suffix = Path(url.split("?", 1)[0]).suffix or ".png"
        label = stem if len(images) == 1 else f"{stem}_{key or index}"
        saved[key] = download_url(url, out_dir / f"{label}{suffix}", echo=echo)
    return saved
