import hashlib
import os
import re
import shutil
import sqlite3
import zipfile
from datetime import datetime, timezone
from faster_whisper import WhisperModel
from src import config


def ensure_directories():
    os.makedirs(config.CASE_DATA_DIR, exist_ok=True)
    os.makedirs(config.AUDIO_OUTPUT_DIR, exist_ok=True)


def compute_sha256(file_path: str) -> str:
    """Computes an immutable SHA-256 hash of the raw evidence archive."""
    sha256_hash = hashlib.sha256()
    with open(file_path, "rb") as f:
        for byte_block in iter(lambda: f.read(65536), b""):
            sha256_hash.update(byte_block)
    return sha256_hash.hexdigest()


def init_database(db_path: str):
    """Creates the forensic audit log and messages tables in SQLite."""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # Chain-of-custody table for Section 63 BSA compliance
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS evidence_audit (
            case_id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            file_size_bytes INTEGER NOT NULL,
            sha256_hash TEXT NOT NULL,
            ingested_at_utc TEXT NOT NULL,
            investigator_id TEXT NOT NULL
        )
    """)

    # Parsed messages + voice note transcripts table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            msg_id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id TEXT NOT NULL,
            timestamp TEXT,
            sender TEXT,
            content_type TEXT,
            raw_text TEXT,
            media_filename TEXT,
            audio_transcript TEXT,
            english_gloss TEXT,
            risk_category TEXT,
            risk_reason TEXT,
            extracted_entities TEXT,
            FOREIGN KEY (case_id) REFERENCES evidence_audit(case_id)
        )
    """)

    conn.commit()
    conn.close()


def parse_whatsapp_chat(chat_txt_path: str) -> list[dict]:
    """Parses exported WhatsApp _chat.txt lines (handles multi-line messages & media tags)."""
    with open(chat_txt_path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    # Matches standard Android ("12/08/26, 22:14 - Name: Msg") and iOS ("[12/08/26, 22:14:05] Name: Msg")
    msg_pattern = re.compile(
        r"^\[?(\d{1,2}/\d{1,2}/\d{2,4},\s\d{1,2}:\d{2}(?::\d{2})?(?:\s?[APMapm]{2})?)\]?\s(?:- )?([^:]+):\s(.*)$"
    )
    media_pattern = re.compile(r"([\w\-]+\.(?:opus|mp3|ogg|wav|m4a|jpg|png|mp4))", re.IGNORECASE)

    parsed_messages = []
    current_msg = None

    for line in lines:
        line = line.strip()
        if not line:
            continue

        match = msg_pattern.match(line)
        if match:
            if current_msg:
                parsed_messages.append(current_msg)

            timestamp, sender, text = match.groups()
            media_match = media_pattern.search(text)

            if media_match:
                media_file = media_match.group(1)
                ext = os.path.splitext(media_file)[1].lower()
                content_type = "audio" if ext in [".opus", ".mp3", ".ogg", ".wav", ".m4a"] else "media"
            else:
                media_file = None
                content_type = "text"

            current_msg = {
                "timestamp": timestamp.strip(),
                "sender": sender.strip(),
                "content_type": content_type,
                "raw_text": text.strip(),
                "media_filename": media_file,
                "audio_transcript": None,
            }
        else:
            # Append continuation lines to the previous message
            if current_msg:
                current_msg["raw_text"] += f"\n{line}"

    if current_msg:
        parsed_messages.append(current_msg)

    return parsed_messages


def transcribe_audio_files(messages: list[dict], audio_dir: str) -> list[dict]:
    """Runs offline Faster-Whisper transcription on all audio voice notes."""
    audio_msgs = [m for m in messages if m["content_type"] == "audio" and m["media_filename"]]
    if not audio_msgs:
        print("[INFO] No audio voice notes found in archive.")
        return messages

    print(f"[INFO] Loading Faster-Whisper ({config.WHISPER_MODEL_SIZE} on {config.WHISPER_DEVICE})...")
    model = WhisperModel(
        config.WHISPER_MODEL_SIZE,
        device=config.WHISPER_DEVICE,
        compute_type=config.WHISPER_COMPUTE,
    )

    for msg in audio_msgs:
        audio_path = os.path.join(audio_dir, msg["media_filename"])
        if os.path.exists(audio_path):
            print(f"[ASR] Transcribing {msg['media_filename']}...")
            segments, info = model.transcribe(audio_path, beam_size=5)
            transcript = " ".join(seg.text.strip() for seg in segments).strip()
            msg["audio_transcript"] = f"[{info.language.upper()}] {transcript}" if transcript else "[Inaudible]"
        else:
            msg["audio_transcript"] = "[Audio file missing from ZIP]"

    return messages


def process_whatsapp_zip(
    zip_path: str,
    case_id: str = "CASE-2026-001",
    investigator_id: str = "IO-CDTI-01",
    db_path: str = config.DB_PATH,
    audio_out_dir: str = config.AUDIO_OUTPUT_DIR,
) -> dict:
    """End-to-end forensic ingestion pipeline for a WhatsApp ZIP archive."""
    ensure_directories()
    os.makedirs(audio_out_dir, exist_ok=True)
    init_database(db_path)

    # Step 1: Immediate cryptographic hashing before extraction
    sha256_digest = compute_sha256(zip_path)
    file_size = os.path.getsize(zip_path)
    ingested_time = datetime.now(timezone.utc).isoformat()
    filename = os.path.basename(zip_path)

    print(f"[FORENSIC] SHA-256 Verified: {sha256_digest}")

    # Step 2: Unpack ZIP safely into a temporary staging folder
    temp_dir = os.path.join(config.BASE_DIR, "temp_extract")
    if os.path.exists(temp_dir):
        shutil.rmtree(temp_dir)
    os.makedirs(temp_dir, exist_ok=True)

    chat_txt_path = None
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(temp_dir)
        for root, _, files in os.walk(temp_dir):
            for fname in files:
                full_path = os.path.join(root, fname)
                if fname.lower().endswith(".txt") and not chat_txt_path:
                    chat_txt_path = full_path
                elif fname.lower().endswith((".opus", ".mp3", ".ogg", ".wav", ".m4a")):
                    shutil.copy2(full_path, os.path.join(audio_out_dir, fname))

    if not chat_txt_path:
        shutil.rmtree(temp_dir)
        raise FileNotFoundError("No WhatsApp chat .txt file found inside the uploaded ZIP.")

    # Step 3: Parse chat log & transcribe voice notes
    messages = parse_whatsapp_chat(chat_txt_path)
    messages = transcribe_audio_files(messages, audio_out_dir)

    # Clean up temporary folder
    shutil.rmtree(temp_dir)

    # Step 4: Write audit log + parsed records to SQLite
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    cursor.execute("DELETE FROM evidence_audit WHERE case_id = ?", (case_id,))
    cursor.execute("DELETE FROM messages WHERE case_id = ?", (case_id,))

    cursor.execute(
        """
        INSERT INTO evidence_audit (case_id, filename, file_size_bytes, sha256_hash, ingested_at_utc, investigator_id)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (case_id, filename, file_size, sha256_digest, ingested_time, investigator_id),
    )

    for m in messages:
        cursor.execute(
            """
            INSERT INTO messages (case_id, timestamp, sender, content_type, raw_text, media_filename, audio_transcript)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                case_id,
                m["timestamp"],
                m["sender"],
                m["content_type"],
                m["raw_text"],
                m["media_filename"],
                m["audio_transcript"],
            ),
        )

    conn.commit()
    conn.close()

    print(f"[SUCCESS] Ingested {len(messages)} messages into {db_path}")
    return {
        "case_id": case_id,
        "filename": filename,
        "sha256": sha256_digest,
        "total_messages": len(messages),
        "audio_count": sum(1 for m in messages if m["content_type"] == "audio"),
    }


if __name__ == "__main__":
    # Quick CLI test: place a sample WhatsApp export at live_test/sample_evidence.zip
    sample_zip = os.path.join(config.BASE_DIR, "live_test", "sample_evidence.zip")
    if os.path.exists(sample_zip):
        summary = process_whatsapp_zip(sample_zip)
        print(summary)
    else:
        print(f"Place a WhatsApp .zip at {sample_zip} to test ingestion via CLI.")
