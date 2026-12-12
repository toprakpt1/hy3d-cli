from __future__ import annotations

from pathlib import Path

from .api import Client
from .browser import Browser, export_cookies
from .config import GEO_URL, LOGIN_URL, PROFILE_DIR
from .errors import ApiError, NotLoggedIn


def login(*, profile: Path | str | None = None, timeout_s: float = 300.0, echo=print) -> None:
    """Open a visible browser and wait until the user finishes the email-code login."""
    target = Path(profile).expanduser() if profile else PROFILE_DIR
    echo(f"profile: {target}")
    echo("Tarayıcı açılıyor; e-posta kodunu girip 'Move in' ile giriş yap.")
    with Browser(headless=False, profile=target, start_url=LOGIN_URL) as browser:
        if browser.is_logged_in():
            echo("zaten giriş yapılmış.")
        else:
            ok = browser.wait_for_login(timeout_s=timeout_s)
            if not ok:
                raise NotLoggedIn(f"{timeout_s:.0f}s içinde giriş tamamlanmadı")
            echo("giriş tamam.")
        # Prove the session works through the API, not just the cookie's presence.
        info = Client(browser).userinfo()
        echo(f"userId: {info.get('userId', '?')}")


def import_profile(source: Path | str, *, profile: Path | str | None = None, echo=print) -> None:
    """Copy the tencent.ai cookies from another Chromium profile into the CLI profile."""
    target = Path(profile).expanduser() if profile else PROFILE_DIR
    echo(f"kaynak profil: {Path(source).expanduser()}")
    cookies = export_cookies(source)
    if not cookies:
        raise NotLoggedIn("kaynak profilde tencent.ai çerezi yok")
    target.mkdir(parents=True, exist_ok=True)
    with Browser(headless=True, profile=target, start_url=GEO_URL) as browser:
        assert browser.context is not None
        browser.context.add_cookies(cookies)  # type: ignore[arg-type]
        info = Client(browser).userinfo()
        if not info.get("userId"):
            raise ApiError("çerezler aktarıldı ama oturum doğrulanamadı")
        echo(f"aktarıldı: {len(cookies)} çerez, userId={info['userId']}")


def status(*, profile: Path | str | None = None, echo=print) -> dict:
    target = Path(profile).expanduser() if profile else PROFILE_DIR
    if not target.exists():
        raise NotLoggedIn(f"profil yok: {target} — `hy3d auth login` çalıştır")
    with Browser(headless=True, profile=target) as browser:
        if not browser.is_logged_in():
            raise NotLoggedIn("oturum yok — `hy3d auth login` çalıştır")
        client = Client(browser)
        info = client.userinfo()
        remaining = client.remaining()
        quota = (remaining.get("data") or remaining) if isinstance(remaining, dict) else {}
        return {"userId": info.get("userId"), "profile": str(target), "quota": quota}
