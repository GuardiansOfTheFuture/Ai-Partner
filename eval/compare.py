"""Replay fixed candidate orders, not a benchmark of embedding or generated answers."""
import json
from pathlib import Path
import sys

from backend.services.retrieval import Passage, rerank


def compare(cases):
    if not cases:
        raise ValueError("需要至少一条带标注的候选列表")
    rows = []
    def rank(items, labels):
        return next((i for i, doc in enumerate(items[:3], 1) if doc.source in labels), 0)
    for case in cases:
        docs = [Passage(*pair) for pair in case["candidates"]]
        target = set(case["relevant"])
        if not target:
            raise ValueError("relevant 不能为空")
        rows.append((rank(docs, target), rank(rerank(case["query"], docs), target)))
    def metrics(ranks):
        n = len(ranks)
        return {"hit@1": sum(x == 1 for x in ranks) / n,
                "hit@3": sum(x > 0 for x in ranks) / n,
                "mrr@3": sum(1 / x if x else 0 for x in ranks) / n}
    return {"n": len(rows), "input": metrics([a for a, _ in rows]),
            "reranked": metrics([b for _, b in rows]),
            "regressions_1based": [i for i, (a, b) in enumerate(rows, 1) if a and (not b or a < b)]}


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("retrieval_cases.json")
    print(json.dumps(compare(json.loads(path.read_text(encoding="utf8"))), indent=2))
