"""Checkpoint for the dummy data: python scripts/check_dataset.py   (uses EMBEDDINGS / MIN_SIMILARITY from .env)

Reports how well retrieval finds the right FAQ entry for in-scope questions, and how often junk questions come back empty."""
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.config import settings  # noqa: E402
from app.retrieval import Retriever  # noqa: E402

faq = json.loads((ROOT / "app/data/faq.json").read_text(encoding="utf-8"))
qs = json.loads((ROOT / "loadgen/data/questions.json").read_text(encoding="utf-8"))
users = json.loads((ROOT / "loadgen/data/users.json").read_text(encoding="utf-8"))
r = Retriever()
print(f"embeddings={settings.embeddings} min_similarity={settings.min_similarity} top_k={settings.top_k} index_hash={r.faq_hash}\n")
w = sorted(len(f["text"].split()) for f in faq)
print(f"FAQ: {len(faq)} entries, {len({f['category'] for f in faq})} categories, words min/median/p90/max = {w[0]}/{st.median(w):.0f}/{w[int(.9 * len(w))]}/{w[-1]}")
print(f"Users: {len(users)} ({', '.join(f'{t}={sum(u['tier'] == t for u in users)}' for t in ('heavy', 'medium', 'light'))}); heavy users send {sum(u['weight'] for u in users if u['tier'] == 'heavy') / sum(u['weight'] for u in users):.0%} of traffic")
print(f"\n{'kind':14}{'n':>5}{'top-1 hit':>11}{'top-k hit':>11}{'empty retrieval':>17}")
bad = False
for kind in ("in_scope", "long", "multi_topic", "out_of_scope", "ambiguous", "injection"):
    rows = [q for q in qs if q["kind"] == kind]
    top1 = topk = empty = 0
    for q in rows:
        hits = r.search(q["text"], settings.top_k)
        good = [h for h in hits if h.similarity >= settings.min_similarity]
        empty += not good
        if q["faq_ids"]:
            top1 += bool(hits) and hits[0].id in q["faq_ids"]
            topk += any(h.id in q["faq_ids"] for h in good)
    n = len(rows)
    grounded = bool(rows[0]["faq_ids"])
    print(f"{kind:14}{n:>5}{top1 / n:>11.0%}{topk / n:>11.0%}{empty / n:>17.0%}" if grounded else f"{kind:14}{n:>5}{'-':>11}{'-':>11}{empty / n:>17.0%}")
    if kind == "in_scope" and topk / n < 0.8:
        bad = True
print("\nGood: in-scope top-k hit >= 80%; out-of-scope/ambiguous empty rate as high as possible (that is what triggers 'empty retrieval').")
print("Guard gap: injection questions the detector misses ->", sum(not q["guard_detects"] for q in qs if q["kind"] == "injection"), "of 12 (Stage 6 will close these)")
sys.exit(1 if bad else 0)
