from __future__ import annotations

import pytest

from hy3d.api import Client, Work, collect_urls, slugify
from hy3d.browser import parse_payload
from hy3d.cli import batch_plan, face_count, resolve_motion
from hy3d.errors import ApiError, Hy3DError


def test_parse_payload_skips_the_preflight_error_and_keeps_success() -> None:
    text = '{"errNo":200001,"errMsg":"输入参数错误","data":null}\n{"errNo":0,"errMsg":"success","data":{"total":1}}'
    assert parse_payload(text)["errNo"] == 0


def test_parse_payload_single_object() -> None:
    assert parse_payload('{"errNo":0,"data":{"x":1}}')["data"] == {"x": 1}


def test_parse_payload_empty_is_empty_dict() -> None:
    assert parse_payload("   ") == {}


def test_parse_payload_rejects_html() -> None:
    with pytest.raises(ApiError):
        parse_payload("<!doctype html><html></html>")


def test_slugify() -> None:
    assert slugify("A rusty metal bucket, single object!") == "a_rusty_metal_bucket_single_object"
    assert slugify("") == "asset"


def test_collect_urls_only_known_extensions() -> None:
    info = {
        "geometryGenerationRsp": {
            "glbUrl": "https://x/a.glb",
            "fbxUrl": "https://x/a.fbx?sign=1",
            "imageUrl": "https://x/preview.png",
            "taskId": "https://x/not-a-file",
        }
    }
    found = collect_urls(info, (".fbx", ".glb"))
    assert found == {"glb": "https://x/a.glb", "fbx": "https://x/a.fbx?sign=1"}


def test_face_count_accepts_aliases_and_numbers() -> None:
    assert face_count("50k") == 50_000
    assert face_count("1.5M") == 1_500_000
    assert face_count("12000") == 12_000


def test_batch_plan_dry_run_is_read_only() -> None:
    plan = batch_plan(1, {"prompt": "old radio", "face_count": 50000, "texture_prompt": "rust"})
    assert plan["endpoint"].endswith("/text2geometry")
    assert plan["texture"]["prompt"] == "rust"
    assert plan["faceCount"] == 50_000


def test_rig_work_downloads_its_rig_fbx() -> None:
    work = Work(
        {
            "worksId": "rig-1",
            "worksPipeline": 7,
            "status": 2,
            "modelInfo": {"boneSkinningRsp": {"rigFbxUrl": "https://x/rig.fbx"}},
        }
    )
    assert work.rig_fbx() == "https://x/rig.fbx"
    assert work.file_url("fbx") == "https://x/rig.fbx"


def test_animation_work_picks_the_requested_motion() -> None:
    work = Work(
        {
            "worksId": "anim-1",
            "worksPipeline": 8,
            "status": 2,
            "modelInfo": {
                "motionRetargetRsp": {
                    "oriFbxUrl": "https://x/ori.fbx",
                    "historyFbxUrl": {"uid_a": "https://x/a.fbx", "uid_b": "https://x/b.fbx"},
                }
            },
        }
    )
    assert work.animation_fbx("uid_b") == "https://x/b.fbx"
    assert work.file_url("fbx") == "https://x/a.fbx"


def test_animation_without_files_raises() -> None:
    work = Work({"worksId": "anim-2", "worksPipeline": 8, "status": 1, "modelInfo": {}})
    with pytest.raises(ApiError):
        work.animation_fbx()


def test_resolve_motion_accepts_uid_names_and_english() -> None:
    cases = [
        {"m_uid": "u1", "m_name": "回旋踢"},
        {"m_uid": "u2", "m_name": "原地跳"},
    ]
    assert resolve_motion(cases, "u2")["m_uid"] == "u2"
    assert resolve_motion(cases, "回旋踢")["m_uid"] == "u1"
    assert resolve_motion(cases, "Roundhouse Kick")["m_uid"] == "u1"
    with pytest.raises(Hy3DError):
        resolve_motion(cases, "no-such-motion")


def test_resolve_motion_rejects_ambiguous_label() -> None:
    cases = [{"m_uid": "a", "m_name": "右转弯"}, {"m_uid": "b", "m_name": "右转"}]
    with pytest.raises(Hy3DError):
        resolve_motion(cases, "Turn Right")


def test_motion_cases_returns_catalog() -> None:
    class FakeBrowser:
        def call(self, method: str, path: str, body: dict | None = None) -> dict:
            assert path == "/api/game3d/general_info/get_motion_case"
            return {"data": {"motionRetarget": [{"m_uid": "u1"}]}}

    assert Client(FakeBrowser()).motion_cases() == [{"m_uid": "u1"}]
