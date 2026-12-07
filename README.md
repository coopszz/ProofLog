# ProofLog: Voice & Text Forensics 🛡️

**Air-Gapped Vernacular Chat & Voice Forensics Engine (Section 63 BSA Compliant)**

ProofLog is a 100% offline digital forensics triage platform designed to ingest exported WhatsApp archives (`.zip`), preserve SHA-256 chain-of-custody integrity, transcribe regional voice notes, detect coded criminal intent across Hinglish/Tanglish slang, and export **Section 63 Bharatiya Sakshya Adhiniyam (BSA)** annexure PDFs.

## Features
* **Immutable Chain of Custody:** Computes SHA-256 hashes upon ingestion and logs exhibit metadata into SQLite.
* **Offline Multilingual ASR:** Transcribes `.opus`, `.mp3`, `.ogg`, `.wav`, and `.m4a` voice notes locally via `faster-whisper`.
* **Vernacular LLM Threat Triage:** Uses local Ollama models (`llama3.2:3b`) with structured Pydantic outputs to decode regional slang/euphemisms and flag risks (*Narcotics*, *Financial Fraud*, *Hawala/Money Laundering*, *Extortion*, *Weapons*).
* **Indian Entity Extraction:** Regex extraction for UPI IDs, Indian mobile numbers, PAN cards, IFSC codes, and crypto wallet addresses.
* **Semantic Forensic Search:** Vector indexing via ChromaDB and multilingual embeddings for concept-based chat search.
* **Section 63 BSA PDF Export:** One-click generation of court-ready forensic annexure PDFs.

## Quick Start
```bash
git clone [https://github.com/](https://github.com/)<your-username>/prooflog.git
cd prooflog
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
ollama pull llama3.2:3b

# Generate synthetic dataset & run pipeline
python scripts/generate_dataset.py
python -m src.ingest
python -m src.ai_engine

# Launch dashboard
streamlit run app.py
```
