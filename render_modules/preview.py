"""Validated preview settings and manager-owned preset/output persistence."""
import json
from pathlib import Path

DEFAULTS = [
    dict(name="Half", resolution=dict(type="relative", value=50), samples=dict(type="relative", value=50)),
    dict(name="Quarter", resolution=dict(type="relative", value=25), samples=dict(type="relative", value=25)),
    dict(name="Quick draft", resolution=dict(type="relative", value=25), samples=dict(type="fixed", value=32)),
]


def settings(value):
    if not isinstance(value, dict) or set(value) != {"resolution", "samples"}:
        raise ValueError("Choose preview resolution and samples")
    result = {}
    for key in ("resolution", "samples"):
        field = value[key]
        if not isinstance(field, dict) or field.get("type") not in ("relative", "fixed"):
            raise ValueError("Choose relative or fixed preview settings")
        kind = field["type"]
        names = ("width", "height") if key == "resolution" and kind == "fixed" else ("value",)
        if set(field) != {"type", *names}:
            raise ValueError("Invalid preview setting fields")
        result[key] = {"type": kind}
        limit = 100 if kind == "relative" else 65536 if key == "resolution" else 16777216
        for name in names:
            number = field[name]
            minimum = 4 if name in ("width", "height") else 1
            if type(number) is not int or not minimum <= number <= limit:
                raise ValueError(f"Preview {key} must be a whole number between {minimum} and {limit}")
            result[key][name] = number
    return result


def presets(root):
    path = root / "preview-presets.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else DEFAULTS


def validate_presets(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 32:
        raise ValueError("Keep between 1 and 32 preview presets")
    result = []
    for value in values:
        if not isinstance(value, dict):
            raise ValueError("Invalid preview preset")
        name = value.get("name", "")
        if not isinstance(name, str) or not name.strip() or len(name) > 60:
            raise ValueError("Give each preset a name of up to 60 characters")
        name = name.strip()
        if name.casefold() in {item["name"].casefold() for item in result}:
            raise ValueError("Preset names must be unique")
        result.append(dict(name=name, **settings({k: value.get(k) for k in ("resolution", "samples")})))
    return result


def reserve_output(destination, allowed_root=None):
    """mkdir reserves a destination across concurrent requests and manager restarts."""
    if not destination or not Path(destination).is_absolute():
        raise ValueError("Set an absolute output path before queuing a preview")
    directory = destination.endswith(("/", "\\"))
    path = Path(destination)
    parent = path if directory else path.parent
    if not parent.name:
        raise ValueError("Choose a named output folder for previews")
    for number in range(1, 10001):
        suffix = "_prev" if number == 1 else f"_prev_{number:02d}"
        target = parent.with_name(parent.name + suffix)
        if allowed_root is not None and not target.resolve().is_relative_to(Path(allowed_root).resolve()):
            raise ValueError("The preview folder must stay inside the mapped output share. Choose an output subfolder.")
        try:
            target.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            continue
        return str(target) + "/" if directory else str(target / path.name)
    raise ValueError("Too many preview folders; choose another output folder")
