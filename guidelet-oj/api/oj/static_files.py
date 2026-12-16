from pathlib import Path, PureWindowsPath


def resolve_inside(root: Path, requested: str) -> Path | None:
    """Resolve a relative path strictly beneath the root, even through symlinks."""
    if not requested or "\x00" in requested:
        return None
    relative = Path(requested)
    windows = PureWindowsPath(requested)
    if relative.anchor or windows.anchor or ".." in windows.parts:
        return None
    try:
        base = root.resolve()
        candidate = (base / relative).resolve()
        if candidate != base and candidate.is_relative_to(base):
            return candidate
    except (OSError, RuntimeError, ValueError):
        return None
    return None


def resolve_static(root: Path, requested: str) -> Path | None:
    """Return a regular file inside the static root, if it exists."""
    candidate = resolve_inside(root, requested)
    try:
        if candidate is not None and candidate.is_file():
            return candidate
    except OSError:
        return None
    return None
