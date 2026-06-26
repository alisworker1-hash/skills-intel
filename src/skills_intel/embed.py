from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from rich.progress import Progress

from ._onet.models import Occupation


class SkillsEmbedder:
    def __init__(
        self,
        occupations: list[Occupation],
        cache_dir: Path,
        model_name: str = "all-MiniLM-L6-v2",
    ):
        self.occupations = occupations
        self.cache_dir = cache_dir
        self.model_name = model_name
        self._model_instance = None
        self._embeddings: np.ndarray | None = None
        self._occ_codes: list[str] | None = None

    def _model(self):
        if self._model_instance is None:
            from sentence_transformers import SentenceTransformer

            self._model_instance = SentenceTransformer(self.model_name)
        return self._model_instance

    def _occupation_text(self, occ: Occupation) -> str:
        description = (occ.description or "")[:200]
        skills = ", ".join(skill.name for skill in occ.top_skills[:5])
        tasks = "; ".join(task.description for task in occ.tasks[:3])
        return f"{occ.title}. {description}. Skills: {skills}. Tasks: {tasks}"

    def build_index(self, force: bool = False) -> None:
        embeddings_path = self.cache_dir / "embeddings.npy"
        codes_path = self.cache_dir / "occ_codes.json"
        if not force and embeddings_path.exists() and codes_path.exists():
            return

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        texts = [self._occupation_text(occ) for occ in self.occupations]
        with Progress() as progress:
            task = progress.add_task("Embedding occupations", total=len(texts))
            model = self._model()
            embeddings = []
            for text in texts:
                embeddings.append(model.encode(text))
                progress.advance(task)
        self._embeddings = np.asarray(embeddings)
        self._occ_codes = [occ.code for occ in self.occupations]
        np.save(embeddings_path, self._embeddings)
        codes_path.write_text(json.dumps(self._occ_codes), encoding="utf-8")

    def semantic_search(self, query: str, top_n: int = 20) -> list[Occupation]:
        embeddings_path = self.cache_dir / "embeddings.npy"
        codes_path = self.cache_dir / "occ_codes.json"
        if self._embeddings is None or self._occ_codes is None:
            if not embeddings_path.exists() or not codes_path.exists():
                self.build_index()
            else:
                self._embeddings = np.load(embeddings_path)
                self._occ_codes = json.loads(codes_path.read_text(encoding="utf-8"))

        query_vec = np.asarray(self._model().encode([query])[0])
        assert self._embeddings is not None
        assert self._occ_codes is not None

        occ_vectors = self._embeddings
        query_norm = np.linalg.norm(query_vec)
        occ_norms = np.linalg.norm(occ_vectors, axis=1)
        denom = occ_norms * query_norm
        scores = np.zeros(len(occ_vectors), dtype=float)
        valid = denom > 0
        scores[valid] = (occ_vectors[valid] @ query_vec) / denom[valid]

        order = np.argsort(scores)[::-1][:top_n]
        occ_by_code = {occ.code: occ for occ in self.occupations}
        return [occ_by_code[code] for code in (self._occ_codes[i] for i in order) if code in occ_by_code]
