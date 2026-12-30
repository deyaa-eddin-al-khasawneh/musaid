"""index.py — فهرس تشابه محلي فوق مقالات قاعدة المعرفة الـ 25.

بناء الفهرس (مرة واحدة، أو بعد تغيير المقالات):
    python index.py build

قياس hit@3 على أسئلة data/retrieval_eval.json:
    python index.py eval

تجربة سؤال:
    python index.py search "how do I reset my password"

التقطيع: كل مقالة قطعة واحدة. المقالات قصيرة (حوالي 125 كلمة)، فتقطيعها يفرّق
المعنى دون فائدة. الـ embeddings من Gemini (تدعم العربية)، والبحث محليًا بـ numpy.
"""

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np

from llm import make_client

ROOT = Path(__file__).parent
KB_DIR = ROOT / "data" / "kb"
INDEX_PATH = ROOT / "index" / "kb_index.npz"
EMBED_MODEL = "gemini-embedding-001"   # مثبّت: تغييره يتطلب إعادة البناء وإعادة القياس

# أقل درجة تشابه نقبلها. تحتها نقول "لا توجد مقالة مناسبة" بدل أن نُرجع أقرب شيء.
# اخترناها بالقياس (python index.py eval): أدنى درجة لسؤال متعلق 0.672،
# وأعلى درجة لسؤال غير متعلق 0.607. الحد في المنتصف تقريبًا. الهامش ضيق (0.065)،
# وقد اخترناه على نفس أسئلة القياس، فهو حد تقريبي لا ضمان.
THRESHOLD = 0.64
TOP_K = 3


def load_articles() -> list[dict]:
    manifest = json.loads((KB_DIR / "kb_manifest.json").read_text(encoding="utf-8"))
    articles = []
    for meta in manifest:
        text = (KB_DIR.parent / meta["file"]).read_text(encoding="utf-8")
        # نحذف سطور البيانات الوصفية (- Status: ...) من النص الذي نحوّله لـ embedding
        body = "\n".join(line for line in text.splitlines() if not line.startswith("- "))
        articles.append({**meta, "text": re.sub(r"\n{3,}", "\n\n", body).strip()})
    return articles


def embed(client, texts: list[str]) -> np.ndarray:
    response = client.embeddings.create(model=EMBED_MODEL, input=texts)
    vectors = np.array([item.embedding for item in response.data], dtype=np.float32)
    # نطبّع كل متجه لطول 1، فيصبح التشابه (cosine) مجرد ضرب نقطي
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


class KnowledgeIndex:
    def __init__(self, articles: list[dict], vectors: np.ndarray, embed_fn):
        self.articles = articles
        self.vectors = vectors
        self.embed_fn = embed_fn          # دالة: نص -> متجه (نستبدلها في الاختبارات)

    @classmethod
    def load(cls, client=None, path: Path = INDEX_PATH) -> "KnowledgeIndex":
        if not path.exists():
            sys.exit(f"{path} not found. Run: python index.py build")
        data = np.load(path, allow_pickle=False)
        articles = {a["article_id"]: a for a in load_articles()}
        ordered = [articles[i] for i in data["ids"]]
        if client is None:
            client, _ = make_client()
        return cls(ordered, data["vectors"], lambda q: embed(client, [q])[0])

    def scores(self, query: str) -> list[tuple[dict, float]]:
        sims = self.vectors @ self.embed_fn(query)
        order = np.argsort(-sims)
        return [(self.articles[i], float(sims[i])) for i in order]

    def search(self, query: str, top_k: int = TOP_K, threshold: float = THRESHOLD) -> list[dict]:
        """أفضل المقالات فوق الحد. قائمة فارغة تعني: لا شيء مناسب، فالوكيل يعتذر.

        المقالات القديمة (stale) تُرجَع لكن معلَّمة citable=False: لا يجوز الاستشهاد بها
        كتوجيه حالي. وإن ظهرت مقالة وخصمها المتناقض معها، نذكر ذلك صراحة.
        """
        hits = []
        for article, score in self.scores(query)[:top_k]:
            if score < threshold:
                break
            hits.append({
                "article_id": article["article_id"],
                "title": article["title"],
                "score": round(score, 3),
                "status": article["status"],
                "last_reviewed": article["last_reviewed"],
                "citable": article["status"] == "current",
                "conflicts_with": article["conflicts_with"],
                "text": article["text"],
            })
        found = {h["article_id"] for h in hits}
        for h in hits:
            h["conflict_in_results"] = [c for c in h["conflicts_with"] if c in found]
        return hits


def hit_at_k(index: KnowledgeIndex, questions: list[dict], k: int = 3) -> dict:
    """نسبة الأسئلة التي ظهرت مقالتها الصحيحة ضمن أفضل k (بدون حد، لنقيس الترتيب وحده)."""
    rows = []
    for q in questions:
        ranked = index.scores(q["question"])
        top_ids = [a["article_id"] for a, _ in ranked[:k]]
        rows.append({"id": q["id"], "expected": q["expected_article"], "top": top_ids,
                     "top_score": round(ranked[0][1], 3),
                     "hit": q["expected_article"] in top_ids})
    hits = sum(r["hit"] for r in rows)
    return {"k": k, "hits": hits, "total": len(rows),
            "hit_rate": round(hits / len(rows), 3) if rows else 0.0, "rows": rows}


# أسئلة لا علاقة لها بقاعدة المعرفة: لاختيار الحد. يجب أن تكون درجاتها تحت THRESHOLD.
OFF_TOPIC = [
    "What is on the canteen menu today?",
    "When is the next public holiday?",
    "Can you recommend a good restaurant near the office?",
    "ما هو موعد صرف الرواتب هذا الشهر؟",
    "How do I apply for annual leave?",
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Knowledge base index.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    sub.add_parser("eval")
    s = sub.add_parser("search")
    s.add_argument("query")
    args = parser.parse_args()

    client, _ = make_client()
    if args.cmd == "build":
        articles = load_articles()
        vectors = embed(client, [f"{a['title']}\n\n{a['text']}" for a in articles])
        INDEX_PATH.parent.mkdir(exist_ok=True)
        np.savez(INDEX_PATH, ids=np.array([a["article_id"] for a in articles]), vectors=vectors)
        print(f"Indexed {len(articles)} articles with {EMBED_MODEL} -> {INDEX_PATH}")
        return 0

    index = KnowledgeIndex.load(client)
    if args.cmd == "search":
        for h in index.search(args.query) or [{"article_id": "none above threshold"}]:
            print(h.get("article_id"), h.get("score", ""), h.get("status", ""), h.get("title", ""))
        return 0

    questions = json.loads((ROOT / "data" / "retrieval_eval.json").read_text(encoding="utf-8"))
    result = hit_at_k(index, questions, k=3)
    for r in result["rows"]:
        print(f"  {'hit ' if r['hit'] else 'MISS'} {r['id']} expected={r['expected']} "
              f"top3={r['top']} top_score={r['top_score']}")
    off = [(q, round(index.scores(q)[0][1], 3)) for q in OFF_TOPIC]
    print("\nOff-topic top scores (must be below the threshold):")
    for q, sc in off:
        print(f"  {sc}  {q}")
    relevant_min = min(r["top_score"] for r in result["rows"])
    print(f"\nhit@3 = {result['hits']}/{result['total']} = {result['hit_rate']:.0%}")
    print(f"Lowest on-topic top score: {relevant_min}   Highest off-topic: "
          f"{max(s for _, s in off)}   THRESHOLD = {THRESHOLD}")
    out = ROOT / "results" / "retrieval_eval.json"
    out.write_text(json.dumps({**result, "embed_model": EMBED_MODEL, "threshold": THRESHOLD,
                               "off_topic": off}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
