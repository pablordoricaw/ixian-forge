"""Symlink the repo's laptop config into the home directory.

    python agents/link_laptop_config.py

Links agents/laptop/common and the part for this OS (linux or macos). Each file
goes to the same path under HOME with a dot on its first segment, so
claude/settings.json becomes ~/.claude/settings.json. A file already at a
target is renamed to <name>.pre-ixian-forge first (.pre-ixian-forge.1 and so
on if that is taken), so nothing is lost. That includes a file a tool wrote in
place of an earlier link. Links that are already right are left alone, so
running it again changes nothing.
"""

import os
import platform
import sys
from pathlib import Path

LAPTOP = Path(__file__).resolve().with_name("laptop")
BACKUP_SUFFIX = ".pre-ixian-forge"
OS_PARTS = {"Linux": "linux", "Darwin": "macos"}


class LinkError(Exception):
    pass


def plan(laptop, home, os_part):
    """Map each target under home to the repo file it should link to."""
    links = {}
    for part in ("common", os_part):
        for source in sorted(p for p in (laptop / part).rglob("*") if p.is_file()):
            relative = source.relative_to(laptop / part)
            target = home / ("." + relative.parts[0]) / Path(*relative.parts[1:])
            if target in links:
                raise LinkError(f"{relative} is in both common and {os_part}: keep it in one.")
            links[target] = source.resolve()
    return links


def free_backup(target):
    """The first of <name>.pre-ixian-forge, .pre-ixian-forge.1, ... that isn't taken."""
    backup = target.with_name(target.name + BACKUP_SUFFIX)
    n = 0
    while backup.exists() or backup.is_symlink():
        n += 1
        backup = target.with_name(f"{target.name}{BACKUP_SUFFIX}.{n}")
    return backup


def link(laptop, home, os_part):
    """Link the files; return what changed, as (action, target) pairs."""
    links = plan(Path(laptop), Path(home), os_part)

    # Check every target before touching any, so a refusal leaves HOME as it was.
    for target in links:
        if target.is_dir() and not target.is_symlink():
            raise LinkError(f"{target} is a directory, not a file.")

    changes = []
    for target, source in links.items():
        if target.is_symlink() and target.resolve() == source:
            continue
        if target.exists() or target.is_symlink():
            target.rename(free_backup(target))
            changes.append(("backed up", target))
        target.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(source, target)
        changes.append(("linked", target))
    return changes


def main():
    os_part = OS_PARTS.get(platform.system())
    if os_part is None:
        print(f"error: no laptop config for {platform.system()}", file=sys.stderr)
        return 1
    try:
        changes = link(LAPTOP, Path.home(), os_part)
    except LinkError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for action, target in changes:
        print(f"{action} {target}")
    if not changes:
        print("Laptop config already linked.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
