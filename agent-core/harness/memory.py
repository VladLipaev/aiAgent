import json
import re


class Encoder:
    """Локальная модель эмбеддингов. Загружается на CPU при первом вызове из заранее скачанных файлов."""
    def __init__(self, path):
        self.path, self.model = path, None

    def __call__(self, text):
        if self.model is None:
            from sentence_transformers import SentenceTransformer
            self.model = SentenceTransformer(self.path, device="cpu", local_files_only=True)
        return self.model.encode(text, normalize_embeddings=True).tolist()


def fact_input(query):
    match = re.fullmatch(r"\s*запомни\b[\s,:]+(.+)", query, flags=re.I|re.S)
    if match:
        text = match[1].strip()
        key, sep, value = text.partition("=")
        if sep:
            if not key.strip() or not value.strip():
                raise ValueError("Формат: запомни ключ = значение")
            return key.strip(), value.strip()
        return text[:80], text


def lookup(db, owner, key):
    return db.execute("SELECT key,value FROM facts WHERE owner=? AND key=?", (owner,key)).fetchone()


def search(db, owner, query, encode, threshold=0.32):
    rows = db.execute("SELECT key,value,vector FROM facts WHERE owner=?", (owner,)).fetchall()
    if not rows:
        return []
    needle = encode(query)
    matches = []
    for row in rows:
        score = sum(a*b for a,b in zip(needle,json.loads(row["vector"]),strict=True))
        if score >= threshold:
            matches.append((score,row["key"],row["value"]))
    return sorted(matches,reverse=True)[:3]

