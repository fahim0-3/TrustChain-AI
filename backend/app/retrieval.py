"""Reciprocal-rank fusion over independently ranked evidence lists."""
def fuse(lexical: list[dict], semantic: list[dict], limit: int, k: int = 60) -> list[dict]:
    hits: dict[str, dict] = {}
    for mode, ranking in (("lexical", lexical), ("semantic", semantic)):
        for rank, item in enumerate(ranking, 1):
            entry = hits.setdefault(item["id"], {**item, "rrf_score": 0.0, "retrieval_modes": []})
            entry["rrf_score"] += 1 / (k + rank)
            entry["retrieval_modes"].append(mode)
    return sorted(hits.values(), key=lambda item: (-item["rrf_score"], item["id"]))[:limit]
