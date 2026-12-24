"""The profile files a person can pick for a farm run (DES-B7 2.3). Pure, no Tk."""
from dataclasses import dataclass
from pathlib import Path

from returns.pipeline import is_successful

from src.profile.profile import Profile, load_profile

PROFILES_DIR = Path(__file__).resolve().parents[2] / "profiles"  # gitignored, like maps/


@dataclass(frozen=True)
class ProfileEntry:
    """One file: the profile, or what is wrong with it."""
    path: Path
    name: str
    profile: Profile | None
    error: str | None

    @property
    def label(self) -> str:
        return self.name if self.profile is not None else f"{self.name} (cannot be used)"


def list_profiles(folder: Path, class_key: str) -> list[ProfileEntry]:
    """Every `*.json` of `folder` by name, without the profiles of other classes. One that cannot be read stays in the
    list with its error: a file that silently disappears is a question nobody can answer. No folder: an empty list."""
    entries = []
    for path in sorted(folder.glob("*.json")):
        read = load_profile(path)
        if not is_successful(read):
            entries.append(ProfileEntry(path, path.stem, None, read.failure().removeprefix(f"{path}: ")))
        elif read.unwrap().class_key == class_key:
            entries.append(ProfileEntry(path, path.stem, read.unwrap(), None))
    return entries
