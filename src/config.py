import os

MODE = os.getenv("PROOFLOG_MODE", "PC").upper()

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASE_DATA_DIR = os.path.join(BASE_DIR, "case_data")
AUDIO_OUTPUT_DIR = os.path.join(CASE_DATA_DIR, "audio_files")
DB_PATH = os.path.join(CASE_DATA_DIR, "master_case.db")
CHROMA_DIR = os.path.join(CASE_DATA_DIR, "chroma_db")

if MODE == "PC":
    WHISPER_MODEL_SIZE = "medium"
    WHISPER_DEVICE = "cpu"
    WHISPER_COMPUTE = "int8"
    OLLAMA_MODEL = "llama3.2:3b"
    EMBEDDING_MODEL = "BAAI/bge-m3"
else:
    WHISPER_MODEL_SIZE = "base"
    WHISPER_DEVICE = "cpu"
    WHISPER_COMPUTE = "int8"
    OLLAMA_MODEL = "llama3.2:3b"
    EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"
