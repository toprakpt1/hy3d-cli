from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .api import Client, Work, slugify
from .auth import import_profile, login
from .auth import status as auth_status
from .browser import Browser, find_chromium
from .config import (
    DEFAULT_FACE_COUNT,
    DEFAULT_MODEL_VERSION,
    FACE_COUNTS,
    MOTION_NAMES,
    PIPELINE_ANIMATION,
    PROFILE_DIR,
    WORKS_TYPE_ROLE,
)
from .errors import Hy3DError
from .jobs import (
    download_textures,
    download_work,
    get_job,
    record_job,
    resolve_work,
    run_hook,
    wait_for,
)


def echo(message: str) -> None:
    print(message, flush=True)


def face_count(value: str) -> int:
    key = value.strip().lower()
    if key in FACE_COUNTS:
        return FACE_COUNTS[key]
    try:
        return int(key)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"face count {value!r}; use {', '.join(FACE_COUNTS)} or a number"
        ) from exc


# --------------------------------------------------------------------------- #
# auth
# --------------------------------------------------------------------------- #
def cmd_auth(args: argparse.Namespace) -> int:
    if args.action == "login":
        login(profile=args.profile, timeout_s=args.timeout)
        return 0
    if args.action == "import":
        import_profile(args.source, profile=args.profile)
        return 0
    info = auth_status(profile=args.profile)
    echo(f"userId: {info['userId']}")
    echo(f"profile: {info['profile']}")
    quota = info.get("quota") or {}
    if quota:
        echo(f"quota: {json.dumps(quota, ensure_ascii=False)[:300]}")
    return 0


# --------------------------------------------------------------------------- #
# geometry
# --------------------------------------------------------------------------- #
def geometry_payload(args: argparse.Namespace) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "worksType": WORKS_TYPE_ROLE,
        "modelVersion": args.model,
        "faceCount": args.face_count,
        "apose": bool(args.apose),
    }
    if args.image:
        payload["endpoint"] = "/api/game3d/geometry_generation/image2geometry"
        payload["singleImage"] = args.image
    else:
        payload["endpoint"] = "/api/game3d/geometry_generation/text2geometry"
        payload["prompt"] = args.prompt
    return payload


def cmd_geo(args: argparse.Namespace) -> int:
    if not args.prompt and not args.image:
        raise Hy3DError("--prompt ya da --image gerekli")
    name = args.name or slugify(args.prompt or Path(args.image).stem)
    payload = geometry_payload(args)

    if args.dry_run:
        echo(json.dumps(payload, indent=2, ensure_ascii=False))
        echo("(dry-run; göndermek için --submit)")
        return 0

    with Browser(headless=not args.headed, profile=args.profile) as browser:
        client = Client(browser)
        if args.geo_id:
            works_id = args.geo_id
            echo(f"resuming {name}: {works_id}")
        else:
            works_id = (
                client.geometry_image(args.image, face_count=args.face_count, apose=args.apose, model_version=args.model)
                if args.image
                else client.geometry_text(args.prompt, face_count=args.face_count, apose=args.apose, model_version=args.model)
            )
            echo(f"submitted {name}: {works_id}")
            record_job(name, geo_id=works_id, prompt=args.prompt, face_count=args.face_count)

        if not args.wait:
            return 0
        work = wait_for(client, works_id, timeout_s=args.timeout, echo=echo)
        if args.out:
            download_work(work, args.out, fmt=args.format, name=name, echo=echo)
        record_job(name, geo_id=works_id, geo_status="done", geo_urls=work.urls())
    return 0


# --------------------------------------------------------------------------- #
# texture
# --------------------------------------------------------------------------- #
def cmd_tex(args: argparse.Namespace) -> int:
    with Browser(headless=not args.headed, profile=args.profile) as browser:
        client = Client(browser)
        source = resolve_work(client, args.source)
        name = args.name or slugify(source.prompt)
        fbx_url = source.source_fbx()
        payload = {
            "endpoint": "/api/game3d/texture_painting/text2texture_v31",
            "fbxUrl": fbx_url,
            "prompt": args.prompt,
            "dependOnWorksId": source.id,
            "worksType": WORKS_TYPE_ROLE,
        }
        if args.dry_run:
            echo(json.dumps(payload, indent=2, ensure_ascii=False))
            echo("(dry-run; göndermek için --submit)")
            return 0

        texture_id = client.texture_text(fbx_url, args.prompt, depend_on_works_id=source.id)
        echo(f"submitted texture for {name}: {texture_id}")
        record_job(name, texture_id=texture_id, texture_prompt=args.prompt)
        if not args.wait:
            return 0
        work = wait_for(client, texture_id, timeout_s=args.timeout, echo=echo)
        if args.out:
            download_work(work, args.out, fmt=args.format, name=f"{name}_textured", echo=echo)
            download_textures(work, args.out, name=name, echo=echo)
        record_job(name, texture_status="done", texture_urls=work.urls())
    return 0


# --------------------------------------------------------------------------- #
# rigging (role/rs) + animation effects (role/ae)
# --------------------------------------------------------------------------- #
def resolve_motion(cases: list[dict[str, Any]], value: str) -> dict[str, Any]:
    """Accept a motion uid, Chinese name or English label."""
    needle = value.strip().lower()
    if not needle:
        raise Hy3DError("--motion boş olamaz")

    def labels(case: dict[str, Any]) -> list[str]:
        name = str(case.get("m_name") or "")
        return [name.lower(), MOTION_NAMES.get(name, "").lower(), str(case.get("m_uid") or "")]

    exact = [c for c in cases if needle in labels(c)]
    matches = exact or [c for c in cases if any(needle in label for label in labels(c) if label)]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise Hy3DError(f"motion bulunamadı: {value} (`hy3d motions` ile listele)")
    options = ", ".join(f"{c.get('m_name')} ({c.get('m_uid')})" for c in matches[:8])
    raise Hy3DError(f"motion belirsiz: {value} -> {options}")


def motion_label(case: dict[str, Any]) -> str:
    name = str(case.get("m_name") or "")
    english = MOTION_NAMES.get(name, "")
    return f"{english} / {name}" if english and english != name else name


def cmd_motions(args: argparse.Namespace) -> int:
    with Browser(headless=True, profile=args.profile) as browser:
        cases = Client(browser).motion_cases()
    if args.json:
        echo(json.dumps(cases, indent=1, ensure_ascii=False))
        return 0
    for case in cases:
        echo(f"{case.get('m_id', '?'):>3}  {case.get('m_uid')}  {motion_label(case)}")
    echo(f"{len(cases)} animasyon şablonu")
    return 0


def cmd_rig(args: argparse.Namespace) -> int:
    with Browser(headless=not args.headed, profile=args.profile) as browser:
        client = Client(browser)
        source = resolve_work(client, args.source)
        name = args.name or slugify(source.prompt or "character")
        fbx_url = source.source_fbx()
        payload = {
            "endpoint": "/api/game3d/bone_skinning/bone_skinning",
            "fbxUrl": fbx_url,
            "isWithBone": bool(args.with_bone),
            "isKeepBone": bool(args.keep_bone),
            "dependOnWorksId": source.id,
            "worksType": WORKS_TYPE_ROLE,
        }
        if args.dry_run:
            echo(json.dumps(payload, indent=2, ensure_ascii=False))
            echo("(dry-run; göndermek için --submit)")
            return 0

        rig_id = client.bone_skinning(
            fbx_url,
            depend_on_works_id=source.id,
            is_with_bone=args.with_bone,
            is_keep_bone=args.keep_bone,
        )
        echo(f"submitted rig for {name}: {rig_id}")
        record_job(name, rig_id=rig_id, rig_from=source.id)
        if not args.wait:
            return 0
        work = wait_for(client, rig_id, timeout_s=args.timeout, echo=echo)
        if args.out:
            download_work(work, args.out, fmt=args.format, name=f"{name}_rigged", echo=echo)
        record_job(name, rig_status="done", rig_urls=work.urls(), rig_fbx=work.rig_fbx())
    return 0


def cmd_anim(args: argparse.Namespace) -> int:
    with Browser(headless=not args.headed, profile=args.profile) as browser:
        client = Client(browser)
        source = resolve_work(client, args.source)
        motion = resolve_motion(client.motion_cases(), args.motion)
        motion_type = str(motion.get("m_uid") or "")
        name = args.name or slugify(source.prompt or "character")

        if source.pipeline == PIPELINE_ANIMATION:
            works_id = source.id
            fbx_url = str(source.animation_info.get("oriFbxUrl") or "")
        else:
            works_id = ""
            fbx_url = str(source.rig_info.get("rigFbxUrl") or "")
        if not fbx_url:
            raise Hy3DError(
                f"{source.id} riglenmemiş; önce `hy3d rig --from {source.id} --submit`"
            )

        payload = {
            "endpoint": "/api/game3d/motion_retarget/motion_retarget",
            "motionType": motion_type,
            "motion": motion_label(motion),
            "fbxUrl": fbx_url,
            ("worksId" if works_id else "dependOnWorksId"): works_id or source.id,
            "worksType": WORKS_TYPE_ROLE,
        }
        if args.dry_run:
            echo(json.dumps(payload, indent=2, ensure_ascii=False))
            echo("(dry-run; göndermek için --submit)")
            return 0

        anim_id = client.motion_retarget(
            motion_type,
            fbx_url,
            depend_on_works_id=source.id if not works_id else "",
            works_id=works_id,
        )
        echo(f"submitted animation for {name}: {anim_id} ({motion_label(motion)})")
        record_job(name, anim_id=anim_id, anim_from=source.id, motion=motion_type)
        if not args.wait:
            return 0
        work = wait_for(client, anim_id, timeout_s=args.timeout, echo=echo)
        if args.out:
            download_work(work, args.out, fmt=args.format, name=f"{name}_anim", echo=echo)
        record_job(name, anim_status="done", anim_urls=work.urls())
    return 0


# --------------------------------------------------------------------------- #
# jobs
# --------------------------------------------------------------------------- #
def cmd_jobs(args: argparse.Namespace) -> int:
    needle = args.query.lower()
    rows: list[tuple[str, Work]] = []
    for name, job in get_job_all().items():
        if needle and needle not in name.lower() and needle not in str(job.get("geo_id", "")).lower():
            continue
        works_id = (
            job.get("anim_id") or job.get("rig_id") or job.get("geo_id") or job.get("texture_id")
        )
        if not works_id:
            continue
        rows.append((name, Work({"worksId": works_id, "prompt": job.get("prompt", "")})))
    for name, work in rows:
        echo(f"{name:<24} {work.id}")

    with Browser(headless=True, profile=args.profile) as browser:
        client = Client(browser)
        works = client.works()
        if args.query:
            works = [w for w in works if args.query.lower() in (w.id + " " + w.prompt).lower()]
        for work in works[: args.limit]:
            echo(work.summary())
    return 0


def get_job_all() -> dict[str, dict[str, Any]]:
    from .jobs import load_state

    return load_state()["jobs"]


def cmd_show(args: argparse.Namespace) -> int:
    with Browser(headless=True, profile=args.profile) as browser:
        work = resolve_work(Client(browser), args.work)
    echo(json.dumps(work.raw, indent=1, ensure_ascii=False))
    return 0


def cmd_wait(args: argparse.Namespace) -> int:
    with Browser(headless=True, profile=args.profile) as browser:
        client = Client(browser)
        work = wait_for(client, args.work, timeout_s=args.timeout, echo=echo)
        if args.out:
            download_work(work, args.out, fmt=args.format, name=args.name, echo=echo)
            download_textures(work, args.out, name=args.name, echo=echo)
    return 0


def cmd_download(args: argparse.Namespace) -> int:
    with Browser(headless=True, profile=args.profile) as browser:
        work = resolve_work(Client(browser), args.work)
    if work.status != 2:
        raise Hy3DError(f"{work.id} not finished yet ({work.status_name}); `hy3d wait {work.id}`")
    name = args.name or slugify(work.prompt)
    saved = download_work(work, args.out, fmt=args.format, name=name, echo=echo)
    download_textures(work, args.out, name=name, echo=echo)
    if args.post_convert:
        run_hook(args.post_convert, name=name, path=saved, echo=echo)
    return 0


# --------------------------------------------------------------------------- #
# batch
# --------------------------------------------------------------------------- #
def cmd_batch(args: argparse.Namespace) -> int:
    items = json.loads(Path(args.file).read_text(encoding="utf-8"))
    if isinstance(items, dict):
        items = items.get("items", [])
    if not isinstance(items, list):
        raise Hy3DError("batch dosyası bir liste ya da {\"items\": [...]} olmalı")
    if args.limit:
        items = items[: args.limit]

    if args.dry_run:
        echo(json.dumps([batch_plan(index, item) for index, item in enumerate(items, 1)], indent=2, ensure_ascii=False))
        echo(f"(dry-run; {len(items)} iş gönderilmedi. Gerçek üretim için --submit)")
        return 0

    failures = 0
    with Browser(headless=not args.headed, profile=args.profile) as browser:
        client = Client(browser)
        for index, item in enumerate(items, 1):
            name = item.get("name") or slugify(item.get("prompt", f"item{index}"))
            prefix = f"[{index}/{len(items)}] {name}"
            try:
                run_batch_item(client, name, item, args, prefix=prefix)
            except Hy3DError as exc:
                failures += 1
                echo(f"{prefix}: HATA {exc}")
                if not args.keep_going:
                    raise
    if failures:
        echo(f"{failures} iş başarısız")
        return 1
    return 0


def batch_plan(index: int, item: dict[str, Any]) -> dict[str, Any]:
    """What ``batch run`` would send, without sending it."""
    name = item.get("name") or slugify(item.get("prompt", f"item{index}"))
    plan: dict[str, Any] = {
        "name": name,
        "endpoint": "/api/game3d/geometry_generation/image2geometry" if item.get("image") else "/api/game3d/geometry_generation/text2geometry",
        "faceCount": item.get("face_count", DEFAULT_FACE_COUNT),
        "apose": bool(item.get("apose", False)),
        "modelVersion": item.get("model", DEFAULT_MODEL_VERSION),
    }
    if item.get("image"):
        plan["singleImage"] = item["image"]
    else:
        plan["prompt"] = item.get("prompt", "")
    if item.get("texture_prompt"):
        plan["texture"] = {
            "endpoint": "/api/game3d/texture_painting/text2texture_v31",
            "prompt": item["texture_prompt"],
        }
    job = get_job(name) or {}
    sent = {k: job[k] for k in ("geo_id", "texture_id") if job.get(k)}
    if sent:
        plan["already_submitted"] = sent
    return plan


def run_batch_item(client: Client, name: str, item: dict[str, Any], args: argparse.Namespace, *, prefix: str) -> None:
    job = get_job(name) or {}
    out_dir = Path(args.out)
    face = item.get("face_count", DEFAULT_FACE_COUNT)
    apose = bool(item.get("apose", False))
    model = item.get("model", DEFAULT_MODEL_VERSION)

    geo_id = job.get("geo_id")
    if geo_id:
        echo(f"{prefix}: geo mevcut ({geo_id}), yeniden gönderilmiyor")
    elif item.get("image"):
        geo_id = client.geometry_image(item["image"], face_count=face, apose=apose, model_version=model)
        record_job(name, geo_id=geo_id, prompt=item.get("prompt", ""), face_count=face)
        echo(f"{prefix}: geo gönderildi {geo_id}")
    else:
        geo_id = client.geometry_text(item.get("prompt", ""), face_count=face, apose=apose, model_version=model)
        record_job(name, geo_id=geo_id, prompt=item.get("prompt", ""), face_count=face)
        echo(f"{prefix}: geo gönderildi {geo_id}")

    geo = wait_for(client, geo_id, timeout_s=args.timeout, echo=lambda m: echo(f"{prefix}: {m}"))
    fbx = download_work(geo, out_dir, fmt="fbx", name=name, echo=echo)
    record_job(name, geo_status="done", geo_file=str(fbx))
    if getattr(args, "post_convert", ""):
        run_hook(args.post_convert, name=name, path=fbx, echo=echo)

    texture_prompt = item.get("texture_prompt")
    if texture_prompt:
        texture_id = (get_job(name) or {}).get("texture_id")
        if texture_id:
            echo(f"{prefix}: texture mevcut ({texture_id}), yeniden gönderilmiyor")
        else:
            texture_id = client.texture_text(
                geo.source_fbx(), texture_prompt, depend_on_works_id=geo_id
            )
            record_job(name, texture_id=texture_id, texture_prompt=texture_prompt)
            echo(f"{prefix}: texture gönderildi {texture_id}")
        tex = wait_for(client, texture_id, timeout_s=args.timeout, echo=lambda m: echo(f"{prefix}: {m}"))
        if tex.urls():
            download_work(tex, out_dir, fmt="fbx", name=f"{name}_textured", echo=echo)
        download_textures(tex, out_dir / "textures", name=name, echo=echo)
        record_job(name, texture_status="done", texture_urls=tex.urls())


# --------------------------------------------------------------------------- #
# doctor
# --------------------------------------------------------------------------- #
def cmd_doctor(args: argparse.Namespace) -> int:
    echo(f"hy3d-cli {__version__}")
    echo(f"python   {sys.version.split()[0]}")
    chromium = find_chromium()
    echo(f"chromium {chromium or 'playwright bundled (indirilmiş olmalı)'}")
    profile = Path(args.profile).expanduser() if args.profile else PROFILE_DIR
    echo(f"profile  {profile} ({'var' if profile.exists() else 'yok'})")
    try:
        info = auth_status(profile=args.profile)
    except Hy3DError as exc:
        echo(f"oturum   yok ({exc})")
        return 1
    echo(f"oturum   userId={info['userId']}")
    echo(f"quota    {json.dumps(info.get('quota') or {}, ensure_ascii=False)[:400]}")
    return 0


# --------------------------------------------------------------------------- #
# parser
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hy3d", description="Tencent HY 3D Studio CLI (role geo + texture)")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    # auth
    auth = sub.add_parser("auth", help="login / import an existing Chromium profile / status")
    auth.add_argument("action", choices=("login", "import", "status"))
    auth.add_argument("--profile", type=Path, default=None, help="CLI profile dir")
    auth.add_argument("--source", type=Path, default=None, help="profile to import from (auth import)")
    auth.add_argument("--timeout", type=float, default=300.0, help="login wait, seconds")
    auth.set_defaults(func=cmd_auth, dry_run=False)

    # geo
    geo = sub.add_parser("geo", help="text/image -> geometry")
    geo.add_argument("--prompt", default="", help="text prompt")
    geo.add_argument("--image", default="", help="already-hosted image URL")
    geo.add_argument("--face-count", type=face_count, default=DEFAULT_FACE_COUNT)
    geo.add_argument("--apose", action="store_true", help="standardized A-pose")
    geo.add_argument("--model", default=DEFAULT_MODEL_VERSION, choices=("v3.1",))
    geo.add_argument("--name", default="", help="ledger name / output file stem")
    geo.add_argument("--out", type=Path, default=None, help="download directory")
    geo.add_argument("--format", default="fbx")
    geo.add_argument("--geo-id", default="", help="resume an existing work instead of submitting")
    geo.add_argument("--wait", action=argparse.BooleanOptionalAction, default=True)
    geo.add_argument("--timeout", type=float, default=3600.0)
    geo.add_argument("--submit", dest="dry_run", action="store_false", help="actually submit")
    geo.add_argument("--dry-run", dest="dry_run", action="store_true", help="payload yaz, gönderme (varsayılan)")
    geo.add_argument("--headed", action="store_true")
    geo.add_argument("--profile", type=Path, default=None)
    geo.set_defaults(func=cmd_geo, dry_run=True)

    # texture
    tex = sub.add_parser("tex", help="texture-paint an existing geometry work")
    tex.add_argument("--from", dest="source", required=True, help="source worksId or ledger name")
    tex.add_argument("--prompt", required=True)
    tex.add_argument("--name", default="")
    tex.add_argument("--out", type=Path, default=None)
    tex.add_argument("--format", default="fbx")
    tex.add_argument("--wait", action=argparse.BooleanOptionalAction, default=True)
    tex.add_argument("--timeout", type=float, default=3600.0)
    tex.add_argument("--submit", dest="dry_run", action="store_false", help="actually submit")
    tex.add_argument("--dry-run", dest="dry_run", action="store_true", help="payload yaz, gönderme (varsayılan)")
    tex.add_argument("--headed", action="store_true")
    tex.add_argument("--profile", type=Path, default=None)
    tex.set_defaults(func=cmd_tex, dry_run=True)

    # rigging (bone binding + skinning)
    rig = sub.add_parser("rig", help="bind bones + skin a finished geometry")
    rig.add_argument("--from", dest="source", required=True, help="source worksId or ledger name")
    rig.add_argument("--with-bone", action="store_true", help="source already has a skeleton")
    rig.add_argument("--keep-bone", action="store_true", help="keep the source skeleton (with --with-bone)")
    rig.add_argument("--name", default="")
    rig.add_argument("--out", type=Path, default=None)
    rig.add_argument("--format", default="fbx")
    rig.add_argument("--wait", action=argparse.BooleanOptionalAction, default=True)
    rig.add_argument("--timeout", type=float, default=3600.0)
    rig.add_argument("--submit", dest="dry_run", action="store_false", help="actually submit")
    rig.add_argument("--dry-run", dest="dry_run", action="store_true", help="payload yaz, gönderme (varsayılan)")
    rig.add_argument("--headed", action="store_true")
    rig.add_argument("--profile", type=Path, default=None)
    rig.set_defaults(func=cmd_rig, dry_run=True)

    # animation effects
    anim = sub.add_parser("anim", help="apply an animation template to a rigged character")
    anim.add_argument("--from", dest="source", required=True, help="rigged worksId or ledger name")
    anim.add_argument("--motion", required=True, help="template name/id (`hy3d motions`)")
    anim.add_argument("--name", default="")
    anim.add_argument("--out", type=Path, default=None)
    anim.add_argument("--format", default="fbx")
    anim.add_argument("--wait", action=argparse.BooleanOptionalAction, default=True)
    anim.add_argument("--timeout", type=float, default=3600.0)
    anim.add_argument("--submit", dest="dry_run", action="store_false", help="actually submit")
    anim.add_argument("--dry-run", dest="dry_run", action="store_true", help="payload yaz, gönderme (varsayılan)")
    anim.add_argument("--headed", action="store_true")
    anim.add_argument("--profile", type=Path, default=None)
    anim.set_defaults(func=cmd_anim, dry_run=True)

    motions = sub.add_parser("motions", help="list animation templates")
    motions.add_argument("--json", action="store_true")
    motions.add_argument("--profile", type=Path, default=None)
    motions.set_defaults(func=cmd_motions)

    # jobs / show / wait / download
    jobs = sub.add_parser("jobs", help="list works")
    jobs.add_argument("query", nargs="?", default="")
    jobs.add_argument("--limit", type=int, default=20)
    jobs.add_argument("--profile", type=Path, default=None)
    jobs.set_defaults(func=cmd_jobs)

    show = sub.add_parser("show", help="dump a work as JSON")
    show.add_argument("work")
    show.add_argument("--profile", type=Path, default=None)
    show.set_defaults(func=cmd_show)

    wait = sub.add_parser("wait", help="wait for a work and optionally download it")
    wait.add_argument("work")
    wait.add_argument("--out", type=Path, default=None)
    wait.add_argument("--format", default="fbx")
    wait.add_argument("--name", default="")
    wait.add_argument("--timeout", type=float, default=3600.0)
    wait.add_argument("--profile", type=Path, default=None)
    wait.set_defaults(func=cmd_wait)

    download = sub.add_parser("download", help="download a finished work")
    download.add_argument("work")
    download.add_argument("--out", type=Path, default=Path("raw"))
    download.add_argument("--format", default="fbx")
    download.add_argument("--name", default="")
    download.add_argument("--post-convert", default="", help="command to run on the file ({name}, {file}, {dir})")
    download.add_argument("--profile", type=Path, default=None)
    download.set_defaults(func=cmd_download)

    # batch
    batch = sub.add_parser("batch", help="run a JSON list of props")
    batch.add_argument("file", type=Path)
    batch.add_argument("--out", type=Path, default=Path("raw"))
    batch.add_argument("--limit", type=int, default=0)
    batch.add_argument("--keep-going", action="store_true")
    batch.add_argument("--timeout", type=float, default=3600.0)
    batch.add_argument("--submit", dest="dry_run", action="store_false", help="actually submit")
    batch.add_argument("--dry-run", dest="dry_run", action="store_true", help="ne göndereceğini yaz (varsayılan)")
    batch.add_argument("--headed", action="store_true")
    batch.add_argument("--post-convert", default="", help="command to run on each downloaded fbx ({name}, {file}, {dir})")
    batch.add_argument("--profile", type=Path, default=None)
    batch.set_defaults(func=cmd_batch, dry_run=True)

    doctor = sub.add_parser("doctor", help="environment + session check")
    doctor.add_argument("--profile", type=Path, default=None)
    doctor.set_defaults(func=cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "auth" and args.action == "import" and not args.source:
        parser.error("auth import --source <profil> gerekli")
    try:
        return int(args.func(args))
    except Hy3DError as exc:
        print(f"hata: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\niptal", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
