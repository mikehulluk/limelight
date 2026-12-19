from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from filelock import FileLock

CACHE_FOLDER_ENV_VAR = "LIMELIGHT_CACHE_FOLDER"


def resolve_cache_folder() -> Path:
    """Limelight's cache folder, made if need be: `$LIMELIGHT_CACHE_FOLDER`, else
    `limelight` in the user's cache folder (`ss.user_cache_folder()`, where
    seriessource's downloads and lightspeed's pyramids also go).

    Limelight caches the fonts it instances and the drawings of SVG images
    here.
    """
    import seriessource as ss

    env_path = os.environ.get(CACHE_FOLDER_ENV_VAR)
    path = Path(env_path).expanduser().resolve() if env_path else ss.user_cache_folder() / "limelight"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_lock(cache_folder: Path, name: str) -> "FileLock":
    """A lock other processes honour, for one thing in the cache folder.

    The cache is shared by every Limelight on the machine - two windows on
    one package, the app and `LL` at once - and each of its files is made
    by reading it, working, and writing it back, so a writer takes the lock
    that names what it is writing and a second process waits for it rather
    than doing the same work over or losing the first's. The lock is a file
    beside the cache, taken with `fcntl` or `msvcrt` as the platform has.
    """

    from filelock import FileLock

    locks = cache_folder / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    return FileLock(locks / f"{name}.lock")
