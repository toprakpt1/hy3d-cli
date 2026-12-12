from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import BrowserContext, Page, sync_playwright

from .config import GEO_URL, LOGIN_URL, PROFILE_DIR, USER_AGENT
from .errors import ApiError, NotLoggedIn

_CHROMIUM_CANDIDATES = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")

_FETCH_JS = """
async ({method, path, body}) => {
  const opts = {
    method,
    credentials: "include",
    headers: {"accept": "application/json, text/plain, */*"},
  };
  if (body !== null) {
    opts.headers["content-type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const response = await fetch(path, opts);
  return {status: response.status, text: await response.text()};
}
"""

_STEALTH_JS = """
Object.defineProperty(navigator, "webdriver", {get: () => undefined});
"""


def find_chromium() -> str | None:
    """Prefer the machine's Chromium so the TLS/UA fingerprint matches a real browser."""
    override = os.environ.get("HY3D_CHROMIUM")
    if override:
        return override
    for name in _CHROMIUM_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    return None


def parse_payload(text: str) -> dict[str, Any]:
    """Parse an API body.

    The site occasionally answers with a pre-flight error object followed by the
    real one on the next line (``{"errNo":200001}\\n{"errNo":0,...}``), so line
    parsing wins over a plain ``json.loads``. When both exist, the successful
    object is the one that matters.
    """
    text = (text or "").strip()
    if not text:
        return {}

    objects: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            objects.append(value)
    if not objects:
        try:
            value = json.loads(text)
        except ValueError as exc:
            raise ApiError(f"unreadable API response: {text[:200]!r}") from exc
        if not isinstance(value, dict):
            raise ApiError(f"unexpected API response: {text[:200]!r}")
        return value

    for obj in reversed(objects):
        if obj.get("errNo") == 0:
            return obj
    return objects[-1]


def _is_login_cookie(cookies: list[dict[str, Any]]) -> bool:
    return any(c.get("name") == "hunyuan_token" and c.get("value") for c in cookies)


class Browser:
    """A logged-in Chromium page used as the transport for the site's JSON API."""

    def __init__(
        self,
        *,
        headless: bool = True,
        profile: Path | str | None = None,
        start_url: str = GEO_URL,
        timeout_ms: int = 60_000,
    ) -> None:
        self.headless = headless
        self.profile = Path(profile).expanduser() if profile else PROFILE_DIR
        self.start_url = start_url
        self.timeout_ms = timeout_ms
        self._pw = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None

    # -- lifecycle --------------------------------------------------------
    def __enter__(self) -> Browser:
        self.profile.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        launch: dict[str, Any] = {
            "user_data_dir": str(self.profile),
            "headless": self.headless,
            "user_agent": USER_AGENT,
            "viewport": {"width": 1440, "height": 900},
            "locale": "en-US",
            "args": [
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled",
            ],
        }
        executable = find_chromium()
        if executable:
            launch["executable_path"] = executable
        else:  # pragma: no cover - depends on the machine
            launch["channel"] = "chromium"

        self.context = self._pw.chromium.launch_persistent_context(**launch)
        self.context.add_init_script(_STEALTH_JS)
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        self.page.goto(self.start_url, wait_until="domcontentloaded", timeout=self.timeout_ms)
        return self

    def __exit__(self, *exc) -> None:
        if self.context is not None:
            self.context.close()
        if self._pw is not None:
            self._pw.stop()
        self.context = None
        self.page = None
        self._pw = None

    # -- session ----------------------------------------------------------
    def cookies(self) -> list[dict[str, Any]]:
        assert self.context is not None
        return self.context.cookies()

    def is_logged_in(self) -> bool:
        return _is_login_cookie(self.cookies())

    def wait_for_login(self, *, timeout_s: float = 300.0, poll_s: float = 2.0) -> bool:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self.is_logged_in():
                return True
            time.sleep(poll_s)
        return False

    # -- transport --------------------------------------------------------
    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        assert self.page is not None
        result = self.page.evaluate(_FETCH_JS, {"method": method, "path": path, "body": body})
        status = int(result.get("status", 0))
        data = parse_payload(str(result.get("text", "")))
        if status in (401, 403):
            raise NotLoggedIn(f"session rejected ({status}); run `hy3d auth login`")
        if status >= 400:
            raise ApiError(
                f"HTTP {status} on {path}",
                err_no=data.get("errNo"),
                err_msg=str(data.get("errMsg", "")),
                status=status,
            )
        if data.get("errNo") not in (None, 0):
            raise ApiError(
                f"{path} -> {data.get('errMsg') or 'request failed'} (errNo={data.get('errNo')})",
                err_no=data.get("errNo"),
                err_msg=str(data.get("errMsg", "")),
            )
        return data


def export_cookies(source_profile: Path | str, *, headless: bool = True) -> list[dict[str, Any]]:
    """Read the tencent.ai cookies of another Chromium profile.

    Works while the source browser is running: only ``Local State`` (the
    encryption key) and a consistent snapshot of ``Default/Cookies`` are copied
    to a throwaway profile, which is then opened instead of the real one. The
    source profile is never launched or written to.
    """
    profile = Path(source_profile).expanduser()
    if not profile.exists():
        raise ApiError(f"profile not found: {profile}")

    source_cookies = profile / "Default" / "Cookies"
    if not source_cookies.exists():
        raise ApiError(f"no cookie database in {profile}")

    with tempfile.TemporaryDirectory(prefix="hy3d-import-") as tmp:
        staging = Path(tmp)
        (staging / "Default").mkdir()
        local_state = profile / "Local State"
        if local_state.exists():
            shutil.copy2(local_state, staging / "Local State")
        # SQLite's backup API gives a consistent snapshot even mid-write.
        with sqlite3.connect(f"file:{source_cookies}?mode=ro", uri=True) as src:
            with sqlite3.connect(staging / "Default" / "Cookies") as dst:
                src.backup(dst)

        with Browser(headless=headless, profile=staging, start_url=LOGIN_URL) as browser:
            cookies = browser.cookies()
        return [c for c in cookies if "tencent" in str(c.get("domain", ""))]
