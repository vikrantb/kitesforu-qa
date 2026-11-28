"""Lists the files git would commit under a root, for the tests that scan this public repo's committed content."""

import subprocess
from pathlib import Path

TOOL_CACHE_DIRS = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache"})


def committed_files(root: Path) -> list[str]:
    """The files git would commit under root; in a tree exported without git metadata, every file but tool caches."""
    if (root / ".git").exists():
        listing = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True,
            check=True,
        )
        return sorted({name for name in listing.stdout.decode("utf-8").split("\0") if name})
    return sorted(
        str(path.relative_to(root))
        for path in root.rglob("*")
        if path.is_file() and not TOOL_CACHE_DIRS.intersection(path.relative_to(root).parts)
    )
