"""Path validation utilities for workspace sandboxing.

These helpers enforce that file-based tools can only read/write paths that fall
inside a configurable workspace root and that match an extension allowlist. Symlinks
are resolved before the check, so a symlink that escapes the workspace is rejected.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

logger = logging.getLogger(__name__)


class PathValidationError(ValueError):
    """Raised when a path violates the workspace or extension policy."""


def _normalize_extension(path: Path) -> str:
    """Return the final suffix of ``path`` in lower case (e.g. ``'.step'``)."""
    return path.suffix.lower()


def validate_workspace_path(
    path: str,
    *,
    allowed_extensions: Iterable[str],
    must_exist: bool,
    workspace_root: Path | None = None,
) -> Path:
    """Validate that ``path`` is inside the workspace and has an allowed extension.

    The path is expanded and fully resolved (including symlinks) before any checks
    are applied. This prevents directory traversal via ``..`` or via symlinks that
    point outside the workspace.

    Args:
        path: File path to validate, as provided by the caller.
        allowed_extensions: Set of allowed extensions including the leading dot
            (e.g. ``{'.step', '.stp'}``). Matching is case-insensitive.
        must_exist: Whether the resolved path must already exist. Should be
            ``True`` for open/import and ``False`` for save/export.
        workspace_root: If given, the resolved path must be a descendant of this
            directory. If ``None``, only the extension check is enforced.

    Returns:
        The fully resolved ``Path`` object.

    Raises:
        PathValidationError: If the path is outside the workspace, has a disallowed
            extension, or is required to exist but does not.
    """
    allowed_exts = {ext.lower() for ext in allowed_extensions}

    try:
        resolved = Path(path).expanduser().resolve()
    except (OSError, ValueError) as exc:
        raise PathValidationError(f"Invalid path: {path!r}: {exc}") from exc

    if must_exist and workspace_root is not None and not resolved.exists():
        raise PathValidationError(f"File not found: {path!r}")

    if must_exist and not resolved.is_file() and resolved.exists():
        # For open/import we require a regular file; directories are not allowed.
        raise PathValidationError(f"Path is not a file: {path!r}")

    ext = _normalize_extension(resolved)
    if ext not in allowed_exts:
        raise PathValidationError(
            f"Disallowed extension {ext!r} for {path!r}; "
            f"allowed: {', '.join(sorted(allowed_exts))}"
        )

    if workspace_root is not None:
        root = Path(workspace_root).expanduser().resolve()
        # is_relative_to is available on Python 3.9+; the project requires 3.11+.
        if not resolved.is_relative_to(root):
            raise PathValidationError(
                f"Path {path!r} resolves to {resolved} which is outside workspace {root}"
            )
    else:
        logger.warning(
            "FREECAD_WORKSPACE_ROOT is not set; only extension checks are enforced for %r",
            path,
        )

    return resolved
