from pathlib import Path

from skills_intel._onet.download import OnetDatabase
from skills_intel._onet.models import Occupation, Skill, Knowledge, Ability, Task
from skills_intel.search import SkillsSearch
from skills_intel.export import Exporter

DEFAULT_CACHE = Path.home() / ".skills-intel" / "cache"


class SkillsIntelligence:
    def __init__(self, cache_dir=DEFAULT_CACHE, auto_download=True):
        self.db = OnetDatabase(cache_dir)
        if auto_download:
            self.db.download()
        self._occupations = None
        self._search = None

    @property
    def occupations(self) -> list[Occupation]:
        if self._occupations is None:
            self._occupations = self.db.get_all_occupations()
        return self._occupations

    @property
    def search(self) -> SkillsSearch:
        if self._search is None:
            self._search = SkillsSearch(self.occupations)
        return self._search

    def export(self) -> Exporter:
        return Exporter(self.occupations)


    def embed(self) -> "SkillsEmbedder":
        if SkillsEmbedder is None:
            raise ImportError("Install skills-intel[embed] for semantic search")
        return SkillsEmbedder(self.occupations, self.db.cache_dir)


try:
    from skills_intel.embed import SkillsEmbedder
except ImportError:
    SkillsEmbedder = None


__all__ = [
    "SkillsIntelligence",
    "Occupation",
    "Skill",
    "Knowledge",
    "Ability",
    "Task",
]
