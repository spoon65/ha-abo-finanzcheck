"""Export files: stored outside the public www folder, downloaded via signed links.

Files live in /config/subbudget_exports (never under /local, which anyone can
read without logging in). The download view requires authentication; the
notification carries links signed for one hour, so a click in the browser
works without an auth header.
"""

from __future__ import annotations

from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
import re

from aiohttp import web

from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant

from .const import DOMAIN

EXPORT_DIR = "subbudget_exports"
URL_BASE = "/api/subbudget/export"
LINK_VALID = timedelta(hours=1)
_SAFE_NAME = re.compile(r"^subbudget-[A-Za-z0-9._-]+$")
_DATA_VIEW = f"{DOMAIN}_export_view"


def export_folder(hass: HomeAssistant) -> Path:
    return Path(hass.config.path(EXPORT_DIR))


def legacy_folder(hass: HomeAssistant) -> Path:
    """Public folder used by v2.6.0/2.6.1 (served at /local without login)."""
    return Path(hass.config.path("www", "subbudget"))


def remove_legacy_files(hass: HomeAssistant) -> None:
    """Delete exports an earlier version left in the public www folder (executor)."""
    folder = legacy_folder(hass)
    if not folder.is_dir():
        return
    for old in folder.glob("*-subbudget-*"):
        old.unlink(missing_ok=True)
    if not any(folder.iterdir()):
        folder.rmdir()


def write_files(hass: HomeAssistant, files: dict[str, str], day: str) -> list[str]:
    """Replace the previous export with ``files`` (executor). Returns file names."""
    folder = export_folder(hass)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("subbudget-*"):
        old.unlink(missing_ok=True)
    names = []
    for name, content in files.items():
        fname = f"subbudget-{day}-{name}"
        (folder / fname).write_text(content, encoding="utf-8")
        names.append(fname)
    remove_legacy_files(hass)
    return names


def signed_link(hass: HomeAssistant, fname: str) -> str:
    return async_sign_path(hass, f"{URL_BASE}/{fname}", LINK_VALID)


FLAGS_URL = "/subbudget_static/flags"


async def async_register_view(hass: HomeAssistant) -> None:
    """Register the export download view and the (public, harmless) flag images."""
    if hass.data.get(_DATA_VIEW) or not getattr(hass, "http", None):
        return
    hass.data[_DATA_VIEW] = True
    hass.http.register_view(ExportDownloadView())
    await hass.http.async_register_static_paths(
        [StaticPathConfig(FLAGS_URL, str(Path(__file__).parent / "flags"), True)]
    )


class ExportDownloadView(HomeAssistantView):
    """Serve an export file to a logged-in user (or a valid signed link)."""

    url = URL_BASE + "/{filename}"
    name = "api:subbudget:export"
    requires_auth = True

    async def get(self, request: web.Request, filename: str) -> web.StreamResponse:
        hass: HomeAssistant = request.app["hass"]
        if not _SAFE_NAME.match(filename):
            return web.Response(status=HTTPStatus.NOT_FOUND)
        path = export_folder(hass) / filename
        if not await hass.async_add_executor_job(path.is_file):
            return web.Response(status=HTTPStatus.NOT_FOUND)
        return web.FileResponse(
            path, headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )
