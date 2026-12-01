from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    project_root: Path
    data_dir: Path
    database_url: str

    @classmethod
    def from_root(cls, root: Path) -> "Settings":
        project_root = Path(root).resolve()
        data_dir = project_root / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        return cls(
            project_root=project_root,
            data_dir=data_dir,
            database_url=f"sqlite:///{(data_dir / 'papertrans.db').as_posix()}",
        )
