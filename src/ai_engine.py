import json
import os
import re
import sqlite3
import chromadb
from chromadb.utils import embedding_functions
import ollama
from pydantic import BaseModel
from src import config


# Pydantic schemas to force strict JSON output from Ollama
class FlaggedItem(BaseModel):
    msg_id: int
    english_gloss: str
    risk_category: str  # "Narcotics", "Financial Fraud", "Hawala/Money Laundering", "Extortion", "Weapons", or "Safe"
    risk_reason: str


class BatchAnalysisResponse(BaseModel):
    results: list[FlaggedItem]


def extract_indian_entities(text: str) -> str:
    """Extracts UPI IDs, Indian phone numbers, PAN, IFSC, and crypto addresses using regex."""
    if not text:
        return ""

    patterns = {
        "UPI": r"\b[a-zA-Z0-9.\-_]{2,256}@[a-zA-Z]{2,64}\b",
        "Phone": r"(?:\+91[\-\s]?)?[6-9]\d{9}\b",
        "PAN": r"\b[A-Z]{5}[0-9]{4}[A-Z]\b",
        "IFSC": r"\b[A-Z]{4}0[A-Z0-9]{6}\b",
        "Crypto": r"\b(?:0x[a-fA-F0-9]{40}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})\b",
    }

    found = []
    for label, pattern in patterns.items():
        matches = re.findall(pattern, text)
        for m in set(matches):
            # Avoid false-positive email domains on UPI check
            if label == "UPI" and any(m.lower().endswith(ext) for ext in [".com", ".in", ".org", ".net", ".edu"]):
                continue
            found.append(f"{label}: {m}")

    return " | ".join(found)


def get_chroma_collection(chroma_dir: str = config.CHROMA_DIR):
    """Initializes persistent ChromaDB with local SentenceTransformer embeddings."""
    os.makedirs(chroma_dir, exist_ok=True)
    client = chromadb.PersistentClient(path=chroma_dir)
    embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
        model_name=config.EMBEDDING_MODEL
    )
    return client.get_or_create_collection(
        name="forensic_messages",
        embedding_function=embed_fn,
        metadata={"hnsw:space": "cosine"},
    )


def analyze_batch_with_ollama(messages_batch: list[dict]) -> dict[int, FlaggedItem]:
    """Sends a batch of Hinglish/Tanglish messages to local Ollama for translation & risk triage."""
    formatted_lines = []
    for m in messages_batch:
        combined_text = m["raw_text"]
        if m["audio_transcript"]:
            combined_text += f" [Voice Note Transcript: {m['audio_transcript']}]"
        formatted_lines.append(f"ID {m['msg_id']} | {m['sender']} ({m['timestamp']}): {combined_text}")

    prompt = (
        "You are an expert Indian Police Cyber Forensics analyst. Analyze these WhatsApp messages "
        "(which may contain Hinglish, Tanglish, Benglish, regional slang, or coded euphemisms like 'peti', 'khoka', 'green packet', 'maal', 'apples').\n"
        "For EVERY message ID provided:\n"
        "1. Provide an accurate English forensic translation/gloss (`english_gloss`).\n"
        "2. Classify `risk_category` into one of: 'Narcotics', 'Financial Fraud', 'Hawala/Money Laundering', 'Extortion', 'Weapons', or 'Safe'.\n"
        "3. Explain why it was flagged in `risk_reason` (or 'Normal conversation' if Safe).\n\n"
        "Messages:\n" + "\n".join(formatted_lines)
    )

    response = ollama.chat(
        model=config.OLLAMA_MODEL,
        messages=[{"role": "user", "content": prompt}],
        format=BatchAnalysisResponse.model_json_schema(),
        options={"temperature": 0.0},
    )

    parsed = BatchAnalysisResponse.model_validate_json(response.message.content)
    return {item.msg_id: item for item in parsed.results}


def run_ai_pipeline(
    case_id: str = "CASE-2026-001",
    db_path: str = config.DB_PATH,
    chroma_dir: str = config.CHROMA_DIR,
    batch_size: int = 40,
):
    """Runs entity extraction, LLM criminal intent triage, and ChromaDB vector indexing."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute(
        "SELECT msg_id, timestamp, sender, content_type, raw_text, audio_transcript FROM messages WHERE case_id = ? ORDER BY msg_id ASC",
        (case_id,),
    )
    rows = [dict(r) for r in cursor.fetchall()]

    if not rows:
        print(f"[WARN] No messages found for {case_id} in {db_path}")
        conn.close()
        return

    print(f"[AI] Starting forensic triage on {len(rows)} messages using {config.OLLAMA_MODEL}...")

    # Process in batches so small local models stay fast and accurate
    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        print(f"[LLM] Analyzing messages {batch[0]['msg_id']} to {batch[-1]['msg_id']}...")

        try:
            ai_results = analyze_batch_with_ollama(batch)
        except Exception as e:
            print(f"[ERROR] Ollama batch failed: {e}")
            ai_results = {}

        for msg in batch:
            mid = msg["msg_id"]
            full_text = f"{msg['raw_text']} {msg['audio_transcript'] or ''}".strip()
            entities = extract_indian_entities(full_text)

            item = ai_results.get(mid)
            gloss = item.english_gloss if item else msg["raw_text"]
            category = item.risk_category if item else "Safe"
            reason = item.risk_reason if item else ""

            msg["english_gloss"] = gloss
            msg["risk_category"] = category
            msg["risk_reason"] = reason
            msg["extracted_entities"] = entities

            cursor.execute(
                """
                UPDATE messages
                SET english_gloss = ?, risk_category = ?, risk_reason = ?, extracted_entities = ?
                WHERE msg_id = ?
                """,
                (gloss, category, reason, entities, mid),
            )

    conn.commit()
    conn.close()

    # Index original text + English gloss into ChromaDB for semantic search
    print(f"[VECTOR] Indexing {len(rows)} messages into ChromaDB ({config.EMBEDDING_MODEL})...")
    collection = get_chroma_collection(chroma_dir)

    ids = [f"{case_id}_{m['msg_id']}" for m in rows]
    documents = [
        f"Original: {m['raw_text']} | Transcript: {m['audio_transcript'] or 'None'} | English: {m['english_gloss']}"
        for m in rows
    ]
    metadatas = [
        {
            "case_id": case_id,
            "msg_id": m["msg_id"],
            "timestamp": m["timestamp"] or "",
            "sender": m["sender"] or "",
            "risk_category": m["risk_category"] or "Safe",
        }
        for m in rows
    ]

    collection.upsert(ids=ids, documents=documents, metadatas=metadatas)
    print(f"[SUCCESS] AI Triage and Vector Indexing complete for {case_id}!")


def semantic_search(query: str, case_id: str = "CASE-2026-001", n_results: int = 10, chroma_dir: str = config.CHROMA_DIR) -> list[dict]:
    """Queries ChromaDB by crime typology or semantic meaning."""
    collection = get_chroma_collection(chroma_dir)
    count = collection.count()
    if count == 0:
        return []

    results = collection.query(
        query_texts=[query],
        n_results=min(n_results, count),
        where={"case_id": case_id},
    )

    hits = []
    if results and results["ids"] and results["ids"][0]:
        for doc, meta, dist in zip(results["documents"][0], results["metadatas"][0], results["distances"][0]):
            hits.append({
                "msg_id": meta["msg_id"],
                "timestamp": meta["timestamp"],
                "sender": meta["sender"],
                "risk_category": meta["risk_category"],
                "similarity": round((1 - dist) * 100, 1),
                "matched_text": doc,
            })
    return hits


if __name__ == "__main__":
    # Make sure your local model is pulled first (e.g., `ollama pull llama3.2:3b` or `llama3.1:8b`)
    run_ai_pipeline()
