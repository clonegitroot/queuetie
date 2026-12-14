"""Submit a project for the active render module."""
import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from asset_paths import platform_name
from render_modules import preflight, renderer, validate_frame_range


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, message, headers, new_url):
        return None


def task_length(value):
    if value == "smart":
        return value
    try:
        size = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Use smart or a number from 0 to 10,000.") from None
    if not 0 <= size <= 10000:
        raise argparse.ArgumentTypeError("Use smart or a number from 0 to 10,000.")
    return size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--manager", default="http://127.0.0.1:8765")
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--end", type=int, default=1)
    parser.add_argument("--step", type=int, default=1)
    parser.add_argument("--priority", type=int, choices=(-1, 0, 1), default=0)
    parser.add_argument("--frames-per-task", type=task_length, metavar="COUNT|smart",
                        help="Maximum frames per task. Use 0 for an even split across available machines")
    parser.add_argument("--output", default="", help="Absolute destination, including optional # placeholders")
    parser.add_argument("--format", choices=tuple(renderer.FORMATS), default="PNG")
    parser.add_argument("--test", action="store_true")
    if getattr(renderer, "SUPPORTS_IGNORING_MISSING_ASSETS", False):
        parser.add_argument("--ignore-missing-assets", action="store_true",
                            help="Render with available Blender links. Missing assets may change the result")
    add_arguments = getattr(renderer, "add_submit_arguments", None)
    if add_arguments is not None:
        add_arguments(parser)
    options = parser.parse_args()
    url = urlsplit(options.manager)
    if (not url.hostname or url.username or url.password or url.query or url.fragment or
            (url.scheme != "https" and (url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost")))):
        parser.error("Use a local HTTP or an HTTPS manager URL")
    try:
        validate_frame_range(options.start, options.end, options.step)
        prepare = getattr(renderer, "prepare_submission", None)
        with prepare(options) if prepare is not None else nullcontext((options.project, {})) as submission:
            project, metadata = submission
            preflight(project, options.format, None)
            params = dict(name=options.project.stem, renderer=renderer.MODULE_ID, start=options.start,
                          end=options.end, step=options.step, output=options.output,
                          output_format=options.format, mode="test" if options.test else "full",
                          priority=options.priority, **metadata)
            if options.frames_per_task is not None:
                params["batch_size"] = options.frames_per_task
            if getattr(options, "ignore_missing_assets", False):
                params.update(ignore_missing_assets="1", source_file=str(options.project.resolve()),
                              source_system=platform_name())
            headers = {"Content-Type": "application/octet-stream", "Content-Length": str(project.stat().st_size)}
            token = os.environ.get("QUEUETIE_SUBMIT_TOKEN")
            if token and url.scheme == "https":
                headers["Authorization"] = f"Bearer {token}"
            with project.open("rb") as source:
                request = Request(options.manager.rstrip("/") + "/jobs?" + urlencode(params), data=source, headers=headers)
                with build_opener(NoRedirect()).open(request, timeout=60) as response:
                    print(json.load(response)["id"])
    except HTTPError as exc:
        with exc:
            try:
                error = json.load(exc).get("error") or str(exc)
            except ValueError:
                error = str(exc)
        parser.exit(1, f"{error}\n")
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
