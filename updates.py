"""Look up published queuetie release packages."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

VERSION = "0.2.13"
REPOSITORY = "clonegitroot/queuetie"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
API = f"repos/{REPOSITORY}/releases/latest"
ASSETS = {
    "macOS": ("queuetie-macos.dmg", "queuetie-macos.zip"),
    "Windows": ("queuetie-windows-setup.exe", "queuetie-windows.zip"),
    "Linux": ("queuetie-linux.deb", "queuetie-linux.tar.gz"),
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, message, headers, new_url):
        return None


def version_tuple(tag):
    if not isinstance(tag, str) or not re.fullmatch(r"v?[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", tag):
        return None
    return tuple(map(int, tag.lstrip("v").split(".")))


def release_status(release):
    tag = release.get("tag_name")
    latest = version_tuple(tag)
    if not latest or release.get("draft") or release.get("prerelease"):
        return {"state": "unavailable"}
    if latest <= version_tuple(VERSION):
        return {"state": "current"}
    uploaded = {asset.get("name") for asset in release.get("assets", []) if asset.get("state") == "uploaded"}
    files = {}
    for platform, names in ASSETS.items():
        name = next((name for name in names if name in uploaded), None)
        if name:
            files[platform] = f"{RELEASES}/download/{tag}/{name}"
    if not files:
        return {"state": "unavailable"}
    return {"state": "available", "latest": tag.lstrip("v"), "downloads": files,
            "release": f"{RELEASES}/tag/{tag}"}


def github_release():
    token = os.environ.get("QUEUETIE_UPDATE_TOKEN", "").strip()
    if not token:
        executable = shutil.which("gh") or next(
            (str(candidate) for candidate in (Path("/opt/homebrew/bin/gh"), Path("/usr/local/bin/gh"))
             if candidate.is_file() and os.access(candidate, os.X_OK)), None)
        if executable:
            try:
                result = subprocess.run([executable, "api", "--hostname", "github.com", API], timeout=6,
                                        capture_output=True, check=True)
                return json.loads(result.stdout)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
    headers = {"Accept": "application/vnd.github+json", "User-Agent": f"queuetie/{VERSION}",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(f"https://api.github.com/{API}", headers=headers)
    with build_opener(NoRedirect()).open(request, timeout=5) as response:
        return json.load(response)


def check_update():
    try:
        result = release_status(github_release())
    except HTTPError as exc:
        result = {"state": "access" if exc.code in (401, 403, 404) else "unreachable"}
        exc.close()
    except (OSError, URLError, ValueError, AttributeError, TypeError):
        result = {"state": "unreachable"}
    return {"installed": VERSION, "release": RELEASES, **result}
