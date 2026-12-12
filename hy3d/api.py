from __future__ import annotations

import json
import re
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from .browser import Browser
from .config import (
    DEFAULT_FACE_COUNT,
    DEFAULT_MODEL_VERSION,
    PIPELINE_ANIMATION,
    PIPELINE_RIGGING,
    STATUS_NAMES,
    WORKS_TYPE_ROLE,
)
from .errors import ApiError

_MODEL_EXTENSIONS = (".fbx", ".glb", ".obj", ".usdz", ".zip", ".blend")
_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")


def request_id() -> str:
    """The UI sends a short random id with every submission."""
    return secrets.token_urlsafe(16)


def slugify(text: str, *, limit: int = 40) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return (text[:limit] or "asset").strip("_")


def _walk(value: Any) -> Iterable[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key), item
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def collect_urls(obj: Any, extensions: tuple[str, ...]) -> dict[str, str]:
    """All ``*Url`` string fields in a modelInfo blob, keyed by their short name."""
    found: dict[str, str] = {}
    for key, value in _walk(obj):
        if not isinstance(value, str) or not value.startswith("http"):
            continue
        clean = value.split("?", 1)[0].lower()
        if not clean.endswith(extensions):
            continue
        name = re.sub(r"Url$", "", key)
        found.setdefault(name, value)
    return found


@dataclass
class Work:
    raw: dict[str, Any]

    @property
    def id(self) -> str:
        return str(self.raw.get("worksId", ""))

    @property
    def status(self) -> int:
        return int(self.raw.get("status", -1) or 0)

    @property
    def status_name(self) -> str:
        return STATUS_NAMES.get(self.status, f"status={self.status}")

    @property
    def prompt(self) -> str:
        return str(self.raw.get("prompt", ""))

    @property
    def pipeline(self) -> int:
        return int(self.raw.get("worksPipeline", 0) or 0)

    @property
    def error(self) -> str:
        info = self.raw.get("modelInfo") or {}
        return str(info.get("errorMsg") or "")

    @property
    def model_info(self) -> dict[str, Any]:
        return self.raw.get("modelInfo") or {}

    @property
    def rig_info(self) -> dict[str, Any]:
        return self.model_info.get("boneSkinningRsp") or {}

    @property
    def animation_info(self) -> dict[str, Any]:
        return self.model_info.get("motionRetargetRsp") or {}

    def urls(self, kind: str = "model") -> dict[str, str]:
        extensions = _MODEL_EXTENSIONS if kind == "model" else _IMAGE_EXTENSIONS
        return collect_urls(self.model_info, extensions)

    def source_fbx(self) -> str:
        urls = self.urls("model")
        if "fbx" in urls:
            return urls["fbx"]
        raise ApiError(f"work {self.id} has no fbxUrl yet ({self.status_name})")

    def rig_fbx(self) -> str:
        url = str(self.rig_info.get("rigFbxUrl") or "")
        if url:
            return url
        raise ApiError(f"work {self.id} has no rigFbxUrl yet ({self.status_name})")

    def animation_fbx(self, motion_type: str = "") -> str:
        """The animated fbx, optionally for one motion template."""
        history = self.animation_info.get("historyFbxUrl") or {}
        if motion_type and history.get(motion_type):
            return str(history[motion_type])
        for url in history.values():
            if url:
                return str(url)
        raise ApiError(
            f"work {self.id} has no animated fbx yet ({self.status_name}); "
            f"templates done: {', '.join(sorted(history)) or 'none'}"
        )

    def file_url(self, fmt: str = "fbx") -> str:
        """Best download URL for this work, accounting for its pipeline."""
        fmt = fmt.lower().lstrip(".")
        if fmt == "fbx":
            if self.pipeline == PIPELINE_ANIMATION:
                return self.animation_fbx()
            if self.pipeline == PIPELINE_RIGGING:
                return self.rig_fbx()
        urls = self.urls("model")
        if fmt in urls:
            return urls[fmt]
        raise ApiError(
            f"no .{fmt} for {self.id}; available: {', '.join(sorted(urls)) or 'none'}"
        )

    def summary(self) -> str:
        urls = self.urls()
        extra = ", ".join(sorted(urls)) or "no files yet"
        text = f"{self.id}  {self.status_name}"
        if self.pipeline:
            text += f"  pipeline={self.pipeline}"
        return f"{text}  [{extra}]  {self.prompt[:60]}"


class Client:
    def __init__(self, browser: Browser) -> None:
        self.browser = browser

    def userinfo(self) -> dict[str, Any]:
        return self.browser.call("GET", "/api/3d/getuserinfo")

    def remaining(self) -> dict[str, Any]:
        return self.browser.call(
            "POST", "/api/game3d/general_info/get_remaining_times", {"requestId": request_id()}
        )

    # -- works ------------------------------------------------------------
    def works(
        self,
        ids: list[str] | None = None,
        *,
        works_type: int = WORKS_TYPE_ROLE,
        pipeline: int = 0,
    ) -> list[Work]:
        body = {
            "worksType": works_type,
            "worksPipeline": pipeline,
            "worksIds": ids or [],
            "requestId": request_id(),
        }
        data = self.browser.call("POST", "/api/game3d/general_info/get_works_list", body)
        return [Work(item) for item in (data.get("data") or {}).get("list", [])]

    def work(self, works_id: str) -> Work:
        found = self.works([works_id])
        if not found:
            raise ApiError(f"work not found: {works_id}")
        return found[0]

    # -- submissions ------------------------------------------------------
    def geometry_text(
        self,
        prompt: str,
        *,
        face_count: int = DEFAULT_FACE_COUNT,
        apose: bool = False,
        model_version: str = DEFAULT_MODEL_VERSION,
        works_type: int = WORKS_TYPE_ROLE,
    ) -> str:
        body = {
            "prompt": prompt,
            "modelVersion": model_version,
            "apose": apose,
            "faceCount": face_count,
            "worksType": works_type,
            "requestId": request_id(),
        }
        data = self.browser.call("POST", "/api/game3d/geometry_generation/text2geometry", body)
        return self._submitted_id(data)

    def geometry_image(
        self,
        image_url: str,
        *,
        face_count: int = DEFAULT_FACE_COUNT,
        apose: bool = False,
        model_version: str = DEFAULT_MODEL_VERSION,
        works_type: int = WORKS_TYPE_ROLE,
    ) -> str:
        body = {
            "singleImage": image_url,
            "modelVersion": model_version,
            "apose": apose,
            "faceCount": face_count,
            "worksType": works_type,
            "requestId": request_id(),
        }
        data = self.browser.call("POST", "/api/game3d/geometry_generation/image2geometry", body)
        return self._submitted_id(data)

    def texture_text(
        self,
        fbx_url: str,
        prompt: str,
        *,
        depend_on_works_id: str,
        works_type: int = WORKS_TYPE_ROLE,
    ) -> str:
        body = {
            "fbxUrl": fbx_url,
            "prompt": prompt,
            "dependOnWorksId": depend_on_works_id,
            "worksType": works_type,
            "requestId": request_id(),
        }
        data = self.browser.call(
            "POST", "/api/game3d/texture_painting/text2texture_v31", body
        )
        return self._submitted_id(data)

    # -- rigging + animation (role/rs, role/ae) ---------------------------
    def motion_cases(self) -> list[dict[str, Any]]:
        """The animation-effect template catalog (uid, Chinese name, previews)."""
        data = self.browser.call(
            "POST", "/api/game3d/general_info/get_motion_case", {"requestId": request_id()}
        )
        return list((data.get("data") or {}).get("motionRetarget") or [])

    def bone_skinning(
        self,
        fbx_url: str,
        *,
        depend_on_works_id: str,
        is_with_bone: bool = False,
        is_keep_bone: bool = False,
        works_type: int = WORKS_TYPE_ROLE,
    ) -> str:
        body = {
            "fbxUrl": fbx_url,
            "isWithBone": is_with_bone,
            "isKeepBone": is_keep_bone,
            "dependOnWorksId": depend_on_works_id,
            "worksType": works_type,
            "requestId": request_id(),
        }
        data = self.browser.call("POST", "/api/game3d/bone_skinning/bone_skinning", body)
        return self._submitted_id(data)

    def motion_retarget(
        self,
        motion_type: str,
        fbx_url: str,
        *,
        depend_on_works_id: str,
        works_id: str = "",
        works_type: int = WORKS_TYPE_ROLE,
    ) -> str:
        body: dict[str, Any] = {
            "motionType": motion_type,
            "fbxUrl": fbx_url,
            "worksType": works_type,
            "requestId": request_id(),
        }
        # Retargeting another motion onto an already animated work sends the
        # work id instead of a dependency id (the UI's regenerate path).
        if works_id:
            body["worksId"] = works_id
        else:
            body["dependOnWorksId"] = depend_on_works_id
        data = self.browser.call(
            "POST", "/api/game3d/motion_retarget/motion_retarget", body
        )
        return self._submitted_id(data)

    @staticmethod
    def _submitted_id(data: dict[str, Any]) -> str:
        works_id = str(data.get("worksId") or "")
        if not works_id:
            raise ApiError(f"submission returned no worksId: {json.dumps(data)[:300]}")
        return works_id
