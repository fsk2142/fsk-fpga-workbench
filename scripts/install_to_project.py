"""Install the FPGA Workbench skills into a project."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
from tempfile import mkdtemp


WORKBENCH = Path(__file__).resolve().parents[1]
SKILL_NAMES = (
    "fpga-handoff-release",
    "fpga-module-scaffold",
    "fpga-rtl-rules",
    "fpga-synth-audit",
    "fpga-verif-flow",
)
MANIFEST = ".fpga-workbench-install.sha256"


class RollbackError(OSError):
    """Keep the stage directory when recovery requires its backups."""


def path_info(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def directory_exists(path):
    info = path_info(path)
    if info is None:
        return False
    if linked(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Expected a directory without a symlink or junction: {path}")
    return True


def read_file(path):
    info = path_info(path)
    if info is None:
        return None
    if linked(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Expected a regular file without a symlink: {path}")
    return path.read_bytes()


def source_cache(name):
    return name == "__pycache__" or name.endswith((".pyc", ".pyo"))


def skill_digest(root, *, source=False):
    """Fingerprint file paths and bytes, including empty directories."""
    digest = hashlib.sha256()

    def visit(directory):
        for path in sorted(directory.iterdir(), key=lambda file: file.name):
            info = path.lstat()
            if linked(info):
                raise ValueError(f"Skill contains a symlink or junction: {path}")
            if path == root / MANIFEST:
                if source:
                    raise ValueError(f"Bundled skill contains a reserved installer file: {path}")
                continue
            if source and source_cache(path.name):
                continue
            relative = path.relative_to(root).as_posix()
            if stat.S_ISDIR(info.st_mode):
                digest.update(json.dumps([relative]).encode("ascii"))
                visit(path)
            elif stat.S_ISREG(info.st_mode):
                file_digest = hashlib.sha256(path.read_bytes()).hexdigest()
                digest.update(json.dumps([relative, file_digest]).encode("ascii"))
            else:
                raise ValueError(f"Skill contains a special file: {path}")

    visit(root)
    return digest.hexdigest()


def manifest_content(digest):
    return f"fsk-fpga-workbench-v1 {digest}\n".encode("ascii")


def known_link(path, source):
    if not path.is_symlink():
        return False
    target = os.readlink(path)
    if os.name == "nt" and target.startswith("\\\\?\\"):
        target = target[4:]
        if target.startswith("UNC\\"):
            target = "\\\\" + target[4:]
    # Compare the direct link target before resolving to reject chains of links.
    return (Path(os.path.abspath(path.parent / target)) == source
            and path.resolve(strict=True) == source)


def skill_state(path, source, source_digest):
    info = path_info(path)
    if info is None:
        return None
    if linked(info):
        if known_link(path, source):
            return "symlink", source_digest
        raise ValueError(f"Skill path is an unexpected symlink or junction: {path}")
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Skill path is not a directory: {path}")
    marker = read_file(path / MANIFEST)
    digest = skill_digest(path)
    if marker is None:
        return "local", digest
    if marker != manifest_content(digest):
        raise ValueError(f"Managed skill has local changes. Move it aside to update it: {path}")
    return "copy", digest


def skill_directory(project, host_folder):
    parent = project / host_folder
    directory_exists(parent)
    path = parent / "skills"
    directory_exists(path)
    return path


def skill_changes(project, destination, source_root, host, mode):
    shadow_root = skill_directory(project, ".dsh") if host == "all" else None
    changes = []
    for name in SKILL_NAMES:
        source = source_root / name
        if not directory_exists(source) or read_file(source / "SKILL.md") is None:
            raise ValueError(f"Bundled skill is missing its SKILL.md: {source}")
        digest = skill_digest(source, source=True)
        if shadow_root is not None:
            shadow_path = shadow_root / name
            shadow = skill_state(shadow_path, source, digest)
            if shadow is not None and shadow[1] != digest:
                raise ValueError(
                    f"Stale DeepSeek skill shadows the shared install: {shadow_path}. "
                    "Update it with --host deepseek if managed, or move it aside before retrying."
                )

        path = destination / name
        current = skill_state(path, source, digest)
        if current == (mode, digest) or (mode == "copy" and current == ("local", digest)):
            continue
        if current is not None and current[0] == "local":
            raise ValueError(f"Existing skill is unmanaged. Move it aside to install Workbench: {path}")
        changes.append((path, source, digest, current))
    return changes


def stage_skill(source, staged, digest, mode):
    if mode == "symlink":
        try:
            staged.symlink_to(source, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            raise ValueError(
                f"Cannot create a skill symlink: {error}. Use --mode copy or enable symlink permissions."
            ) from error
    else:
        shutil.copytree(
            source, staged, symlinks=True,
            ignore=lambda _directory, names: [name for name in names if source_cache(name)],
        )
        if skill_digest(staged) != digest:
            raise ValueError(f"Bundled skill changed during installation. Retry: {source}")
        (staged / MANIFEST).write_bytes(manifest_content(digest))


def _workbench_version() -> str:
    pkg = WORKBENCH / "package.json"
    if pkg.is_file():
        try:
            return str(json.loads(pkg.read_text(encoding="utf-8")).get("version") or "unknown")
        except (OSError, ValueError):
            pass
    return "unknown"


def publish(stage, changes, destination, mode):
    import sys
    ver = _workbench_version()
    for path, source, digest, _current in changes:
        stage_skill(source, stage / path.name, digest, mode)

    created = []
    moved = []
    try:
        for directory in (destination.parent, destination):
            if not directory_exists(directory):
                directory.mkdir()
                created.append(directory)
        for path, source, digest, current in changes:
            if skill_state(path, source, digest) != current:
                raise ValueError(f"Skill changed during installation. Retry: {path}")
            if current is not None:
                ver_suffix = f" -> v{ver}" if ver != "unknown" else ""
                print(f"[update] {path.name}{ver_suffix}", file=sys.stderr)
                backup = stage / (path.name + ".previous")
                path.rename(backup)
                moved.append((backup, path))
            staged = stage / path.name
            staged.rename(path)
            moved.append((path, staged))
    except BaseException:
        try:
            for src, destination_path in reversed(moved):
                src.rename(destination_path)
            for directory in reversed(created):
                directory.rmdir()
        except OSError as error:
            raise RollbackError(f"Installation rollback failed. Backups are in {stage}: {error}") from error
        raise


def install(target, host, mode):
    if not directory_exists(target):
        raise ValueError(f"--target must be an existing project directory: {target}")
    project = target.resolve(strict=True)
    if project != Path(os.path.abspath(target)):
        raise ValueError(f"--target crosses a symlink or junction. Use the project path {project}")
    source_root = WORKBENCH / "skills"
    if not directory_exists(source_root) or project.is_relative_to(source_root):
        raise ValueError("--target must be outside the Workbench source skills directory")

    lock = project / ".fpga-workbench-install.lock"
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ValueError(f"Another Workbench installation may be active: {lock}") from error
    try:
        destination = skill_directory(project, ".dsh" if host == "deepseek" else ".agents")
        changes = skill_changes(project, destination, source_root, host, mode)
        if changes:
            stage = Path(mkdtemp(prefix=".fpga-workbench-install-", dir=project))
            cleanup = True
            try:
                publish(stage, changes, destination, mode)
            except RollbackError:
                cleanup = False
                raise
            finally:
                if cleanup:
                    shutil.rmtree(stage, ignore_errors=True)
        return destination
    finally:
        lock.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, type=Path, help="Existing project directory")
    parser.add_argument("--host", required=True, choices=("codex", "deepseek", "all"),
                        help="Use shared .agents/skills for codex or all and .dsh/skills for deepseek")
    parser.add_argument("--mode", choices=("copy", "symlink"), default="copy",
                        help="Copy the bundled skills (default) or link to this Workbench checkout")
    args = parser.parse_args()
    try:
        destination = install(args.target, args.host, args.mode)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(destination)


if __name__ == "__main__":
    main()
