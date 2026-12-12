"""MCP server for HY 3D Studio.

Exposes the CLI's pipeline (geometry -> texture -> rig -> animation) as MCP
tools over stdio. Each tool drives the same logged-in Chromium profile the
``hy3d`` CLI uses, so ``hy3d auth login`` once is enough.

Nothing may be written to stdout: it is the MCP transport. All diagnostics go
to stderr.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from .api import Client, slugify
from .browser import Browser
from .cli import motion_label, resolve_motion
from .config import MOTION_NAMES
from .errors import Hy3DError
from .jobs import (
    download_textures,
    download_work,
    record_job,
    resolve_work,
    wait_for,
)

mcp = FastMCP(
    "hy3d",
    instructions=(
        "Tencent HY 3D Studio pipeline. Generate characters/props (geometry), "
        "texture-paint them, bind bones (rigging), and apply animation templates. "
        "Work ids are long strings like '<userId>-1-<uuid>'. Submitted jobs are "
        "asynchronous: set wait=true (default) to block until finished, otherwise "
        "call hy3d_wait later. Downloads go to out_dir when given."
    ),
)


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1, default=str)


def _browser() -> Browser:
    return Browser(headless=True)


def _noop(_: str) -> None:
    pass


def _work_summary(work: Any) -> dict[str, Any]:
    return {
        "works_id": work.id,
        "status": work.status,
        "status_name": work.status_name,
        "pipeline": work.pipeline,
        "prompt": work.prompt,
        "error": work.error,
        "files": work.urls(),
    }


def _finish(
    work: Any,
    *,
    out_dir: str,
    name: str,
    suffix: str,
    fmt: str = "fbx",
) -> dict[str, Any]:
    result = _work_summary(work)
    if out_dir:
        saved = download_work(
            work, Path(out_dir).expanduser(), fmt=fmt, name=f"{name}{suffix}", echo=_noop
        )
        result["saved"] = str(saved)
        result["textures"] = {
            key: str(path)
            for key, path in download_textures(
                work, Path(out_dir).expanduser() / "textures", name=name, echo=_noop
            ).items()
        }
    return result


# --------------------------------------------------------------------------- #
# read-only tools
# --------------------------------------------------------------------------- #
@mcp.tool()
async def hy3d_status() -> str:
    """Session user id and remaining daily generation quota."""

    def run() -> dict[str, Any]:
        with _browser() as browser:
            client = Client(browser)
            info = client.userinfo()
            remaining = client.remaining()
        quota = (remaining.get("data") or remaining) if isinstance(remaining, dict) else {}
        return {"userId": info.get("userId"), "quota": quota}

    return _dump(await asyncio.to_thread(run))


@mcp.tool()
async def hy3d_list_works(pipeline: int = 0, query: str = "", limit: int = 20) -> str:
    """List works. pipeline: 0=all, 2=geometry, 6=texture, 7=rig, 8=animation."""

    def run() -> list[dict[str, Any]]:
        with _browser() as browser:
            works = Client(browser).works(pipeline=pipeline)
        if query:
            needle = query.lower()
            works = [w for w in works if needle in f"{w.id} {w.prompt}".lower()]
        return [_work_summary(w) for w in works[:limit]]

    return _dump(await asyncio.to_thread(run))


@mcp.tool()
async def hy3d_get_work(work: str) -> str:
    """Raw JSON of one work (worksId or ledger name)."""

    def run() -> dict[str, Any]:
        with _browser() as browser:
            return resolve_work(Client(browser), work).raw

    return _dump(await asyncio.to_thread(run))


@mcp.tool()
async def hy3d_motions() -> str:
    """Available animation templates (uid, Chinese name, English label)."""

    def run() -> list[dict[str, Any]]:
        with _browser() as browser:
            cases = Client(browser).motion_cases()
        return [
            {
                "id": case.get("m_id"),
                "uid": case.get("m_uid"),
                "name": case.get("m_name"),
                "english": MOTION_NAMES.get(str(case.get("m_name") or ""), ""),
            }
            for case in cases
        ]

    return _dump(await asyncio.to_thread(run))


# --------------------------------------------------------------------------- #
# generation
# --------------------------------------------------------------------------- #
@mcp.tool()
async def hy3d_generate_geometry(
    prompt: str = "",
    image_url: str = "",
    face_count: int = 50_000,
    apose: bool = False,
    name: str = "",
    wait: bool = True,
    out_dir: str = "",
    timeout_s: int = 3600,
) -> str:
    """Text or image -> geometry. Give prompt, image_url, or both (image wins)."""

    def run() -> dict[str, Any]:
        stem = name or slugify(prompt or "asset")
        with _browser() as browser:
            client = Client(browser)
            if image_url:
                works_id = client.geometry_image(
                    image_url, face_count=face_count, apose=apose
                )
            elif prompt:
                works_id = client.geometry_text(prompt, face_count=face_count, apose=apose)
            else:
                raise Hy3DError("prompt or image_url is required")
            record_job(stem, geo_id=works_id, prompt=prompt, face_count=face_count)
            result: dict[str, Any] = {"works_id": works_id, "name": stem, "status": "submitted"}
            if not wait:
                return result
            work = wait_for(client, works_id, timeout_s=timeout_s, echo=_noop)
            result.update(_finish(work, out_dir=out_dir, name=stem, suffix=""))
            record_job(stem, geo_status="done", geo_urls=work.urls())
            return result

    return _dump(await asyncio.to_thread(run))


@mcp.tool()
async def hy3d_texture(
    work: str,
    prompt: str,
    name: str = "",
    wait: bool = True,
    out_dir: str = "",
    timeout_s: int = 3600,
) -> str:
    """Texture-paint a finished geometry work."""

    def run() -> dict[str, Any]:
        with _browser() as browser:
            client = Client(browser)
            source = resolve_work(client, work)
            stem = name or slugify(source.prompt or "asset")
            texture_id = client.texture_text(
                source.source_fbx(), prompt, depend_on_works_id=source.id
            )
            record_job(stem, texture_id=texture_id, texture_prompt=prompt)
            result: dict[str, Any] = {
                "works_id": texture_id,
                "name": stem,
                "status": "submitted",
            }
            if not wait:
                return result
            finished = wait_for(client, texture_id, timeout_s=timeout_s, echo=_noop)
            result.update(_finish(finished, out_dir=out_dir, name=stem, suffix="_textured"))
            record_job(stem, texture_status="done", texture_urls=finished.urls())
            return result

    return _dump(await asyncio.to_thread(run))


@mcp.tool()
async def hy3d_rig(
    work: str,
    with_bone: bool = False,
    keep_bone: bool = False,
    name: str = "",
    wait: bool = True,
    out_dir: str = "",
    timeout_s: int = 3600,
) -> str:
    """Bind bones and skin a finished character geometry (standard A/T pose).

    with_bone: the source already has a skeleton. keep_bone: keep that skeleton
    instead of rebinding (only meaningful with with_bone).
    """

    def run() -> dict[str, Any]:
        with _browser() as browser:
            client = Client(browser)
            source = resolve_work(client, work)
            stem = name or slugify(source.prompt or "character")
            rig_id = client.bone_skinning(
                source.source_fbx(),
                depend_on_works_id=source.id,
                is_with_bone=with_bone,
                is_keep_bone=keep_bone,
            )
            record_job(stem, rig_id=rig_id, rig_from=source.id)
            result: dict[str, Any] = {"works_id": rig_id, "name": stem, "status": "submitted"}
            if not wait:
                return result
            finished = wait_for(client, rig_id, timeout_s=timeout_s, echo=_noop)
            result.update(_finish(finished, out_dir=out_dir, name=stem, suffix="_rigged"))
            record_job(stem, rig_status="done", rig_urls=finished.urls())
            return result

    return _dump(await asyncio.to_thread(run))


@mcp.tool()
async def hy3d_animate(
    work: str,
    motion: str,
    name: str = "",
    wait: bool = True,
    out_dir: str = "",
    timeout_s: int = 3600,
) -> str:
    """Apply an animation template to a rigged character.

    motion: template uid, Chinese name or English label (see hy3d_motions).
    """

    def run() -> dict[str, Any]:
        with _browser() as browser:
            client = Client(browser)
            source = resolve_work(client, work)
            case = resolve_motion(client.motion_cases(), motion)
            motion_type = str(case.get("m_uid") or "")
            stem = name or slugify(source.prompt or "character")
            works_id = source.id if source.pipeline == 8 else ""
            fbx_url = str(
                (source.animation_info.get("oriFbxUrl") if works_id else "")
                or source.rig_info.get("rigFbxUrl")
                or ""
            )
            if not fbx_url:
                raise Hy3DError(
                    f"{source.id} is not rigged; call hy3d_rig first"
                )
            anim_id = client.motion_retarget(
                motion_type,
                fbx_url,
                depend_on_works_id="" if works_id else source.id,
                works_id=works_id,
            )
            record_job(stem, anim_id=anim_id, anim_from=source.id, motion=motion_type)
            result: dict[str, Any] = {
                "works_id": anim_id,
                "name": stem,
                "motion": motion_label(case),
                "status": "submitted",
            }
            if not wait:
                return result
            finished = wait_for(client, anim_id, timeout_s=timeout_s, echo=_noop)
            result.update(
                _finish(finished, out_dir=out_dir, name=f"{stem}_{motion_type[:8]}", suffix="")
            )
            record_job(stem, anim_status="done", anim_urls=finished.urls())
            return result

    return _dump(await asyncio.to_thread(run))


@mcp.tool()
async def hy3d_wait(
    work: str, out_dir: str = "", timeout_s: int = 3600
) -> str:
    """Wait for a submitted work to finish, optionally downloading it."""

    def run() -> dict[str, Any]:
        with _browser() as browser:
            client = Client(browser)
            source = resolve_work(client, work)
            finished = wait_for(client, source.id, timeout_s=timeout_s, echo=_noop)
            stem = slugify(finished.prompt or "asset")
            result = _work_summary(finished)
            if out_dir:
                result.update(_finish(finished, out_dir=out_dir, name=stem, suffix=""))
            return result

    return _dump(await asyncio.to_thread(run))


@mcp.tool()
async def hy3d_download(
    work: str, format: str = "fbx", out_dir: str = "raw", name: str = ""
) -> str:
    """Download a finished work (rig/animation aware)."""

    def run() -> dict[str, Any]:
        with _browser() as browser:
            source = resolve_work(Client(browser), work)
        if source.status != 2:
            raise Hy3DError(f"{source.id} is not finished yet ({source.status_name})")
        stem = name or slugify(source.prompt or "asset")
        saved = download_work(
            source, Path(out_dir).expanduser(), fmt=format, name=stem, echo=_noop
        )
        textures = download_textures(
            source, Path(out_dir).expanduser() / "textures", name=stem, echo=_noop
        )
        return {
            "works_id": source.id,
            "saved": str(saved),
            "textures": {key: str(path) for key, path in textures.items()},
        }

    return _dump(await asyncio.to_thread(run))


def main() -> None:
    try:
        mcp.run()
    except KeyboardInterrupt:  # pragma: no cover
        sys.exit(130)


if __name__ == "__main__":
    main()
