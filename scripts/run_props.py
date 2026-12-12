#!/usr/bin/env python3
"""Drive a whole prop list through HY 3D: geometry -> texture -> download.

Unlike ``hy3d batch`` (one prop at a time) this keeps a few jobs in flight, polls
them all with a single request, and starts the texture pass as soon as a geometry
is ready. State lives next to the manifest, so a stopped run resumes where it
left off and nothing is submitted twice.

The site answers HTTP 429 when too many generations are in flight, so the
runner keeps a small pool, paces submissions and backs off on 429 instead of
giving up.

    python3 scripts/run_props.py --manifest props.json
    python3 scripts/run_props.py --manifest props.json --submit --convert 'python3 convert.py --name {name} --file {file}'

Without ``--submit`` it only prints the plan.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hy3d.api import Client
from hy3d.browser import Browser
from hy3d.errors import ApiError, Hy3DError
from hy3d.jobs import download_url, run_hook

DONE = "done"
FAILED = "failed"


def log(message: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {message}", flush=True)


def load_state(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"props": {}}


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def credits(client: Client) -> int:
    data = client.remaining()
    payload = data.get("data") or data
    try:
        return int(payload.get("remainingTimes", 0))
    except (TypeError, ValueError):
        return 0


def tally(state: dict) -> dict:
    props = state["props"].values()
    return {
        "total": len(state["props"]),
        "done": sum(1 for p in props if p.get("stage") == DONE),
        "geo": sum(1 for p in props if p.get("geo_status") == DONE),
        "tex": sum(1 for p in props if p.get("tex_status") == DONE),
        "failed": sum(1 for p in props if p.get("failed")),
    }


def write_status(path: Path, manifest: Path, state: dict, note: str) -> None:
    c = tally(state)
    lines = [
        "# hy3d-cli batch status",
        "",
        f"- manifest: `{manifest.name}`",
        f"- tamamlanan: **{c['done']}/{c['total']}** (geometri {c['geo']}, dokulu {c['tex']})",
    ]
    if c["failed"]:
        lines.append(f"- hata: {c['failed']}")
    if note:
        lines.append(f"- not: {note}")
    lines += ["", "| prop | geometri | doku | sahne | dosya |", "|---|---|---|---|---|"]
    for name, prop in state["props"].items():
        lines.append(
            f"| {name} | {prop.get('geo_status') or '-'} | {prop.get('tex_status') or '-'} | "
            f"{'OK' if prop.get('stage') == DONE else (prop.get('failed') or '-')} | "
            f"`{prop.get('file') or '-'}` |"
        )
    remaining = [n for n, p in state["props"].items() if p.get("stage") != DONE]
    lines += ["", f"## Kalanlar ({len(remaining)})", ""]
    if remaining:
        lines += [f"- {name}" for name in remaining]
    else:
        lines.append("- (yok, hepsi tamam)")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def plan(items: list[dict]) -> None:
    for index, item in enumerate(items, 1):
        print(f"{index:2}. {item['name']}")
        print(f"    geo: {item.get('prompt', '')}")
        if item.get("texture_prompt"):
            print(f"    tex: {item['texture_prompt']}")


def is_active(prop: dict) -> bool:
    for key in ("geo", "tex"):
        if prop.get(f"{key}_id") and prop.get(f"{key}_status") not in (DONE, FAILED):
            return True
    return False


class Runner:
    def __init__(self, client: Client, args: argparse.Namespace, state: dict) -> None:
        self.client = client
        self.args = args
        self.state = state
        self.props = state["props"]
        self.out = args.out
        self.attempts: dict[str, int] = {}
        self.stop_reason = ""
        self.cooldown_until = 0.0
        self.next_submit = 0.0
        self.prefer_texture = False

    # -- polling -----------------------------------------------------------
    def poll(self) -> None:
        ids = [
            prop[key]
            for prop in self.props.values()
            for key in ("geo_id", "tex_id")
            if prop.get(key) and prop.get(key.replace("_id", "_status")) not in (DONE, FAILED)
        ]
        if not ids:
            return
        try:
            works = {w.id: w for w in self.client.works(ids)}
        except ApiError as exc:
            log(f"poll hatası: {exc}")
            return
        for prop in self.props.values():
            self._collect(prop, works)

    def _collect(self, prop: dict, works: dict) -> None:
        for key in ("geo", "tex"):
            work_id = prop.get(f"{key}_id")
            if not work_id or prop.get(f"{key}_status") in (DONE, FAILED):
                continue
            work = works.get(work_id)
            if work is None:
                continue
            stamp = str(work.raw.get("updatedAt") or "")
            seen = prop.get(f"_{key}_seen") or {}
            if seen.get("stamp") != stamp:
                prop[f"_{key}_seen"] = {"stamp": stamp, "since": time.time()}
            elif time.time() - float(seen.get("since", time.time())) > self.args.stall_min * 60:
                prop[f"{key}_status"] = FAILED
                prop["failed"] = f"{work_id} {self.args.stall_min:.0f} dk ilerlemedi"
                log(f"takıldı {prop['item']['name']}: {prop['failed']}")
                continue
            if work.status == 2:
                if work.error and not work.urls():
                    prop[f"{key}_status"] = FAILED
                    prop["failed"] = work.error
                    log(f"{key} hatası {prop['item']['name']}: {work.error}")
                    continue
                if work.error:
                    log(f"uyarı {prop['item']['name']} ({key}): {work.error} — dosya var, devam")
                prop[f"{key}_status"] = DONE
                prop[f"{key}_urls"] = work.urls()
                try:
                    url = work.source_fbx()
                except ApiError as exc:
                    prop["failed"] = str(exc)
                    log(f"dosya yok {prop['item']['name']}: {exc}")
                    continue
                if key == "geo":
                    prop["fbx_url"] = url
                path = self.out / f"{prop['item']['name']}.fbx"
                if path.exists() and path.stat().st_size > 0 and key == "geo":
                    log(f"geo hazır (dosya var): {path.name}")
                else:
                    download_url(url, path)
                    log(f"{'dokulu' if key == 'tex' else 'geo'} indi: {path.name}")
                prop["file"] = str(path)
                if prop.get("geo_status") == DONE and prop.get("tex_status") == DONE:
                    self._finish(prop)
            elif work.status == 3:
                # Server-side death (busy / bad request): no files will ever
                # come from this id. Reset the job so it is resubmitted on a
                # later run; give up only after three deaths.
                deaths = int(prop.get(f"_{key}_deaths", 0)) + 1
                prop[f"_{key}_deaths"] = deaths
                prop.pop(f"{key}_id", None)
                prop.pop(f"{key}_status", None)
                prop.pop(f"_{key}_seen", None)
                if key == "geo":
                    prop.pop("fbx_url", None)
                if deaths >= 3:
                    prop["failed"] = work.error or "sunucu işi üç kez düşürdü"
                log(f"{key} düştü {prop['item']['name']} ({deaths}/3): {work.error} — kuyruğa geri alındı")
            # While a job is queued/running the server may already carry a
            # "server busy" errorMsg; that is not a failure. Only a finished
            # job (status 2) without files counts, handled above. A job that
            # truly stalls is caught by the stall check.

    def _finish(self, prop: dict) -> None:
        prop["stage"] = DONE
        log(f"tamam: {prop['item']['name']}")
        if self.args.convert and not prop.get("converted"):
            try:
                run_hook(self.args.convert, name=prop["item"]["name"], path=Path(prop["file"]))
                prop["converted"] = True
            except Hy3DError as exc:
                prop["convert_error"] = str(exc)
                log(f"convert hatası {prop['item']['name']}: {exc}")

    # -- submissions -------------------------------------------------------
    def pending(self) -> list[tuple[str, dict]]:
        geo = [("geo", p) for p in self.props.values() if not p.get("geo_id") and not p.get("failed")]
        tex = [
            ("tex", p)
            for p in self.props.values()
            if p.get("geo_status") == DONE
            and not p.get("tex_id")
            and not p.get("failed")
            and p["item"].get("texture_prompt")
        ]
        if self.prefer_texture and tex:
            return [tex[0]] + geo
        return geo + tex

    def submit(self, kind: str, prop: dict) -> bool:
        item = prop["item"]
        try:
            if kind == "geo":
                prop["geo_id"] = self.client.geometry_text(
                    item["prompt"], face_count=item.get("face_count", 50000), apose=False
                )
                prop["geo_status"] = "queued"
            else:
                url = prop.get("fbx_url")
                if not url:
                    # Resumed prop: geometry finished in an earlier run.
                    url = self.client.work(prop["geo_id"]).source_fbx()
                    prop["fbx_url"] = url
                prop["tex_id"] = self.client.texture_text(
                    url, item["texture_prompt"], depend_on_works_id=prop["geo_id"]
                )
                prop["tex_status"] = "queued"
            log(f"{'geo' if kind == 'geo' else 'doku'} gönderildi: {item['name']}")
            self.prefer_texture = kind == "geo"
            return True
        except ApiError as exc:
            if exc.status == 429:
                self.cooldown_until = time.time() + self.args.backoff
                log(f"429: {self.args.backoff:.0f}s bekleniyor")
                return False
            hits = self.attempts.get(item["name"], 0) + 1
            self.attempts[item["name"]] = hits
            if hits >= 3:
                prop["failed"] = str(exc)
                log(f"vazgeçildi {item['name']}: {exc}")
            else:
                self.cooldown_until = time.time() + self.args.backoff
                log(f"hata {item['name']} ({hits}/3): {exc}")
            return False

    # -- main loop ---------------------------------------------------------
    def run(self) -> int:
        log(f"oturum {self.client.userinfo().get('userId')}, kalan hak {credits(self.client)}")
        last_report = 0.0
        while True:
            self.poll()
            now = time.time()
            inflight = sum(1 for p in self.props.values() if is_active(p))

            if not self.stop_reason and inflight < self.args.max_inflight and now >= self.cooldown_until:
                candidates = self.pending()
                if candidates and now >= self.next_submit:
                    kind, prop = candidates[0]
                    if credits(self.client) <= 0:
                        self.stop_reason = "günlük hak bitti"
                        log(self.stop_reason)
                    elif self.submit(kind, prop):
                        self.next_submit = time.time() + self.args.gap
                        inflight = sum(1 for p in self.props.values() if is_active(p))

            save_state(self.args.state, self.state)
            if now - last_report > 60:
                c = tally(self.state)
                log(
                    f"durum {c['done']}/{c['total']} (geo {c['geo']}, doku {c['tex']}, "
                    f"hata {c['failed']}) uçuşta {inflight} {self.stop_reason}"
                )
                write_status(self.args.status, self.args.manifest, self.state, self.stop_reason)
                last_report = now

            busy = any(is_active(p) for p in self.props.values())
            waiting = (not self.stop_reason) and bool(self.pending()) and any(
                not p.get("failed") for p in self.props.values()
            )
            if not busy and not waiting:
                break
            if not busy and self.stop_reason:
                break
            time.sleep(self.args.poll)

        save_state(self.args.state, self.state)
        write_status(self.args.status, self.args.manifest, self.state, self.stop_reason)
        c = tally(self.state)
        if self.stop_reason:
            left = [n for n, p in self.props.items() if p.get("stage") != DONE]
            log(f"DURDU ({self.stop_reason}) — kalan {len(left)}: {', '.join(left)}")
            return 1
        log(f"bitti: {c['done']}/{c['total']} (hata {c['failed']})")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=Path("raw"))
    parser.add_argument("--state", type=Path, default=None)
    parser.add_argument("--status", type=Path, default=None)
    parser.add_argument("--poll", type=float, default=20.0)
    parser.add_argument("--max-inflight", type=int, default=4)
    parser.add_argument("--gap", type=float, default=15.0, help="seconds between submissions")
    parser.add_argument("--backoff", type=float, default=90.0, help="wait after HTTP 429")
    parser.add_argument("--limit", type=int, default=0, help="only the first N props")
    parser.add_argument("--stall-min", type=float, default=120.0, help="mark a job failed if it does not move")
    parser.add_argument("--convert", default="", help="post-convert command for each textured fbx")
    parser.add_argument("--profile", type=Path, default=None)
    parser.add_argument("--submit", action="store_true")
    args = parser.parse_args()

    data = json.loads(args.manifest.read_text(encoding="utf-8"))
    items = data.get("items", data) if isinstance(data, dict) else data
    if args.limit:
        items = items[: args.limit]
    if not args.submit:
        plan(items)
        print(f"\n{len(items)} prop (dry-run; gerçek üretim için --submit)")
        return 0

    args.state = args.state or args.manifest.with_suffix(".state.json")
    args.status = args.status or args.manifest.with_suffix(".status.md")
    state = load_state(args.state)
    for item in items:
        prop = state["props"].setdefault(item["name"], {"item": item})
        # Still-unsubmitted props follow the current manifest (new prompts,
        # face counts); jobs already sent keep their original item.
        if not prop.get("geo_id"):
            prop["item"] = item
    save_state(args.state, state)
    args.out.mkdir(parents=True, exist_ok=True)

    with Browser(headless=True, profile=args.profile) as browser:
        runner = Runner(Client(browser), args, state)
        try:
            return runner.run()
        except KeyboardInterrupt:
            save_state(args.state, state)
            write_status(args.status, args.manifest, state, "kullanıcı durdurdu")
            return 130


if __name__ == "__main__":
    raise SystemExit(main())
