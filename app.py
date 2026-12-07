import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
import pandas as pd
import streamlit as st
from fpdf import FPDF

from src import config
from src.ingest import process_whatsapp_zip
from src.ai_engine import run_ai_pipeline, semantic_search

st.set_page_config(
    page_title="ProofLog | Offline Forensic Chat Triage",
    page_icon="🛡️",
    layout="wide",
)


def load_case_audit(case_id: str, db_path: str = config.DB_PATH) -> dict | None:
    if not os.path.exists(db_path):
        return None
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("SELECT * FROM evidence_audit WHERE case_id = ?", (case_id,))
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None


def load_case_messages(case_id: str, db_path: str = config.DB_PATH) -> pd.DataFrame:
    if not os.path.exists(db_path):
        return pd.DataFrame()
    conn = sqlite3.connect(db_path)
    df = pd.read_sql_query(
        "SELECT * FROM messages WHERE case_id = ? ORDER BY msg_id ASC",
        conn,
        params=(case_id,),
    )
    conn.close()
    return df


def get_available_cases(db_path: str = config.DB_PATH) -> list[str]:
    if not os.path.exists(db_path):
        return []
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT case_id FROM evidence_audit ORDER BY ingested_at_utc DESC")
    cases = [r[0] for r in cur.fetchall()]
    conn.close()
    return cases


def clean_latin1(text: str) -> str:
    """Sanitizes Unicode characters so standard FPDF fonts never crash on emojis or Tamil/Hindi scripts."""
    if not text:
        return ""
    return str(text).encode("latin-1", errors="replace").decode("latin-1")


def generate_bsa_pdf(audit: dict, flagged_df: pd.DataFrame) -> bytes:
    """Compiles a Section 63 BSA (Bharatiya Sakshya Adhiniyam) Digital Evidence Annexure PDF."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Header
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 10, "DIGITAL FORENSIC ANALYSIS REPORT (SECTION 63 BSA ANNEXURE)", ln=True, align="C")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Generated Offline on: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}", ln=True, align="C")
    pdf.ln(6)

    # Chain of Custody Metadata Box
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, "1. CHAIN OF CUSTODY & INTEGRITY VERIFICATION", ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Case ID: {clean_latin1(audit['case_id'])}", ln=True)
    pdf.cell(0, 6, f"Investigator ID: {clean_latin1(audit['investigator_id'])}", ln=True)
    pdf.cell(0, 6, f"Source Exhibit File: {clean_latin1(audit['filename'])} ({audit['file_size_bytes']} bytes)", ln=True)
    pdf.cell(0, 6, f"Ingestion Timestamp (UTC): {clean_latin1(audit['ingested_at_utc'])}", ln=True)
    pdf.set_font("Courier", "B", 9)
    pdf.multi_cell(0, 6, f"SHA-256 Digest: {audit['sha256_hash']}")
    pdf.ln(6)

    # Flagged Evidence Section
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, f"2. FLAGGED EVIDENTIARY RECORDS ({len(flagged_df)} ITEMS)", ln=True)
    pdf.ln(2)

    for _, row in flagged_df.iterrows():
        pdf.set_font("Helvetica", "B", 10)
        header = f"Msg #{row['msg_id']} | {row['timestamp']} | Sender: {row['sender']} | Category: {row['risk_category']}"
        pdf.multi_cell(0, 6, clean_latin1(header))

        pdf.set_font("Helvetica", "", 9)
        pdf.multi_cell(0, 5, clean_latin1(f"Original Text: {row['raw_text']}"))
        if row.get("audio_transcript"):
            pdf.multi_cell(0, 5, clean_latin1(f"Voice Transcript: {row['audio_transcript']}"))
        if row.get("english_gloss"):
            pdf.multi_cell(0, 5, clean_latin1(f"Forensic English Gloss: {row['english_gloss']}"))
        if row.get("extracted_entities"):
            pdf.multi_cell(0, 5, clean_latin1(f"Extracted Entities: {row['extracted_entities']}"))
        pdf.multi_cell(0, 5, clean_latin1(f"AI Triage Note: {row['risk_reason']}"))
        pdf.ln(4)

    return pdf.output(dest="S").encode("latin-1")

# --- SIDEBAR: CASE SELECTION & LIVE INGESTION ---
st.sidebar.title("🛡️ ProofLog Forensics")
st.sidebar.caption(f"Hardware Mode: **{config.MODE}** | LLM: `{config.OLLAMA_MODEL}`")
st.sidebar.success("🔒 100% Air-Gapped Local Execution")

st.sidebar.divider()
st.sidebar.subheader("1. Select Sealed Case")
cases = get_available_cases()
selected_case = st.sidebar.selectbox("Loaded Case Files", cases if cases else ["No cases found"])

st.sidebar.divider()
st.sidebar.subheader("2. Live Evidence Ingestion")
with st.sidebar.form("live_upload_form"):
    new_case_id = st.text_input("New Case ID", value="CASE-LIVE-002")
    investigator_id = st.text_input("Investigator ID", value="IO-CDTI-01")
    uploaded_zip = st.file_uploader("Upload WhatsApp Export (.zip)", type=["zip"])
    run_live = st.form_submit_button("Ingest, Hash & Analyze Offline")

if run_live and uploaded_zip is not None:
    with st.spinner("Computing SHA-256, transcribing audio, and running local AI triage..."):
        with tempfile.NamedTemporaryFile(delete=False, suffix=".zip") as tmp:
            tmp.write(uploaded_zip.read())
            tmp_zip_path = tmp.name

        try:
            process_whatsapp_zip(
                zip_path=tmp_zip_path,
                case_id=new_case_id,
                investigator_id=investigator_id,
            )
            run_ai_pipeline(case_id=new_case_id)
            st.sidebar.success(f"Ingested {new_case_id} successfully!")
            st.rerun()
        finally:
            if os.path.exists(tmp_zip_path):
                os.remove(tmp_zip_path)


# --- MAIN DASHBOARD ---
st.title("Air-Gapped Vernacular Chat & Voice Forensics Engine")

if not cases or selected_case == "No cases found":
    st.warning("No ingested cases found. Run `ingest.py` and `ai_engine.py`, or upload a WhatsApp `.zip` in the sidebar.")
    st.stop()

audit = load_case_audit(selected_case)
df = load_case_messages(selected_case)

# Chain of Custody Banner
if audit:
    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
        c1.markdown(f"**Exhibit:** `{audit['filename']}`")
        c2.markdown(f"**Investigator:** `{audit['investigator_id']}`")
        c3.markdown(f"**Messages:** `{len(df)}`")
        flagged_count = len(df[~df["risk_category"].isin(["Safe", "Unclassified", None, ""])])
        c4.markdown(f"**Flagged Alerts:** `:red[{flagged_count}]`")
        st.code(f"SHA-256 Chain-of-Custody Hash: {audit['sha256_hash']}", language="text")

# Tabs for Investigator Workflows
tab_triage, tab_semantic, tab_explorer = st.tabs([
    "🚨 AI Threat Triage & BSA Export",
    "🔍 Semantic Vernacular Search",
    "📂 Full Chat & Voice Log",
])

# TAB 1: FLAGGED THREATS & PDF REPORT
with tab_triage:
    flagged_df = df[~df["risk_category"].isin(["Safe", "Unclassified", None, ""])].copy()

    col_f1, col_f2 = st.columns([3, 1])
    with col_f1:
        categories = ["All Flagged"] + sorted(flagged_df["risk_category"].dropna().unique().tolist())
        chosen_cat = st.selectbox("Filter by Crime Typology", categories)
    with col_f2:
        st.write("")
        if audit and not flagged_df.empty:
            pdf_bytes = generate_bsa_pdf(audit, flagged_df)
            st.download_button(
                label="📄 Export Section 63 BSA PDF",
                data=pdf_bytes,
                file_name=f"{selected_case}_Section63_BSA_Report.pdf",
                mime="application/pdf",
                use_container_width=True,
            )

    display_flagged = flagged_df if chosen_cat == "All Flagged" else flagged_df[flagged_df["risk_category"] == chosen_cat]

    if display_flagged.empty:
        st.info("No messages flagged under this category.")
    else:
        for _, row in display_flagged.iterrows():
            with st.container(border=True):
                top_l, top_r = st.columns([3, 1])
                top_l.markdown(f"**Msg #{row['msg_id']}** | `{row['timestamp']}` | **Sender:** `{row['sender']}`")
                top_r.error(f"🚩 {row['risk_category']}")

                st.markdown(f"**Original:** {row['raw_text']}")
                if row["audio_transcript"]:
                    st.markdown(f"**🎙️ Voice Transcript:** `{row['audio_transcript']}`")
                    audio_path = os.path.join(config.AUDIO_OUTPUT_DIR, str(row["media_filename"]))
                    if os.path.exists(audio_path):
                        st.audio(audio_path)

                st.markdown(f"**Forensic English Gloss:** *{row['english_gloss']}*")
                st.caption(f"**AI Reasoning:** {row['risk_reason']}")
                if row["extracted_entities"]:
                    st.warning(f"**Extracted Artifacts:** {row['extracted_entities']}")

# TAB 2: SEMANTIC VERNACULAR SEARCH
with tab_semantic:
    st.markdown("Search by **criminal intent or concept** (e.g., *'cash pickup at station'*, *'drug delivery'*, *'fake job payment'*). Finds matching Hinglish/Tanglish slang even when exact English keywords are absent.")
    query = st.text_input("Enter semantic forensic query:", placeholder="e.g., cash transfer or narcotics delivery")
    top_k = st.slider("Number of results", min_value=3, max_value=25, value=8)

    if query:
        hits = semantic_search(query=query, case_id=selected_case, n_results=top_k)
        if not hits:
            st.info("No semantic matches found.")
        else:
            for h in hits:
                with st.container(border=True):
                    c_a, c_b = st.columns([4, 1])
                    c_a.markdown(f"**Msg #{h['msg_id']}** | `{h['timestamp']}` | **{h['sender']}** | Tag: `{h['risk_category']}`")
                    c_b.metric("Match Score", f"{h['similarity']}%")
                    st.write(h["matched_text"])

# TAB 3: FULL CHAT LOG
with tab_explorer:
    search_kw = st.text_input("Exact keyword / phone / UPI filter:")
    view_df = df.copy()
    if search_kw:
        mask = view_df.apply(lambda r: search_kw.lower() in str(r.values).lower(), axis=1)
        view_df = view_df[mask]

    st.dataframe(
        view_df[["msg_id", "timestamp", "sender", "content_type", "raw_text", "audio_transcript", "english_gloss", "risk_category", "extracted_entities"]],
        use_container_width=True,
        hide_index=True,
    )
