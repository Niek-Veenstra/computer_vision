"""Stage dataset versions with the same inherited access rights as their destination."""

from contextlib import contextmanager
from pathlib import Path
import shutil
from uuid import uuid4


@contextmanager
def dataset_staging_directory(versions_dir: Path, prefix: str):
    """Keep unpublished data hidden without inheriting TemporaryDirectory's private ACL.

    On Windows a private temporary directory can carry an owner-only DACL into
    the final dataset after rename, making it invisible to a different account
    running the dashboard. Creating this sibling normally inherits the dataset
    root's intended permissions while retaining atomic publication by rename.
    """
    versions_dir = Path(versions_dir)
    versions_dir.mkdir(parents=True, exist_ok=True)
    stage = versions_dir / f"{prefix}{uuid4().hex}"
    stage.mkdir()
    try:
        yield stage
    finally:
        if stage.exists():
            if stage.is_symlink() or stage.resolve().parent != versions_dir.resolve():
                raise ValueError("Refusing to clean staging path outside dataset version root")
            shutil.rmtree(stage)
