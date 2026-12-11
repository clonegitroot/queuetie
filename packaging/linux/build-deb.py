"""Build the architecture-independent Debian desktop launcher package."""
from io import BytesIO
from pathlib import Path, PurePosixPath
import sys
import tarfile


def tar_bytes(entries, include_directories=False):
    payload = BytesIO()
    with tarfile.open(fileobj=payload, mode="w:gz", format=tarfile.GNU_FORMAT) as archive:
        if include_directories:
            directories = {parent for name, _, _ in entries for parent in PurePosixPath(name).parents}
            for path in sorted(directories, key=lambda parent: (len(parent.parts), str(parent))):
                member = tarfile.TarInfo("./" + str(path) if path.parts else "./")
                member.type, member.mode = tarfile.DIRTYPE, 0o755
                member.uname = member.gname = "root"
                archive.addfile(member)
        for name, data, mode in sorted(entries):
            member = tarfile.TarInfo(name)
            member.size, member.mode = len(data), mode
            member.uname = member.gname = "root"
            archive.addfile(member, BytesIO(data))
    return payload.getvalue()


def ar_member(name, content):
    header = f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(content):<10}`\n".encode()
    return header + content + (b"\n" if len(content) % 2 else b"")


def build(suite, version, icon, output):
    control = (
        f"Package: queuetie\nVersion: {version}\nArchitecture: all\nSection: graphics\n"
        "Priority: optional\nMaintainer: queuetie\nRecommends: xdg-utils, zenity\n"
        "Description: Local-first render manager for creatives\n"
        " Installs manager and worker launchers. The default launcher uses Blender for its runtime.\n"
    )
    files = []
    for path in suite.rglob("*"):
        if path.is_file():
            files.append((f"./opt/queuetie/{path.relative_to(suite)}", path.read_bytes(), path.stat().st_mode & 0o777))
    for role, name in (("Manager", "queuetie"), ("Worker", "queuetie Worker")):
        command = f"queuetie-{role.lower()}"
        script = f'#!/bin/sh\nexec /opt/queuetie/Start-{role}.sh "$@"\n'
        desktop = (f"[Desktop Entry]\nType=Application\nName={name}\nExec={command}\n"
                   "Icon=queuetie\nTerminal=true\nCategories=Graphics;Utility;\n")
        files.append((f"./usr/bin/{command}", script.encode(), 0o755))
        if role == "Manager":
            files.append((f"./usr/share/applications/{command}.desktop", desktop.encode(), 0o644))
    files.append(("./usr/bin/queuetie-queue-backup",
                  b"#!/bin/sh\nexec /opt/queuetie/Queue-Backup.sh\n", 0o755))
    files.append(("./usr/share/applications/queuetie-queue-backup.desktop",
                  b"[Desktop Entry]\nType=Application\nName=queuetie Queue Backup\n"
                  b"Exec=queuetie-queue-backup\nIcon=queuetie\nTerminal=false\nCategories=Graphics;Utility;\n", 0o644))
    files.append(("./usr/share/icons/hicolor/320x320/apps/queuetie.png", icon.read_bytes(), 0o644))
    output.write_bytes(b"!<arch>\n" + ar_member("debian-binary", b"2.0\n")
                       + ar_member("control.tar.gz", tar_bytes([("./control", control.encode(), 0o644)]))
                       + ar_member("data.tar.gz", tar_bytes(files, include_directories=True)))


if __name__ == "__main__":
    build(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]))
