import asyncio
import os
import random
import subprocess
import zipfile
from datetime import datetime, timedelta
import edge_tts

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_TEST_DIR = os.path.join(BASE_DIR, "live_test")
STAGING_DIR = os.path.join(BASE_DIR, "temp_dataset_build")

SENDERS = [
    "+91 98401 22310 (Vikram)",
    "+91 98204 55192 (Rohan)",
    "+91 99402 88104 (Karthik)",
    "+91 97110 33489 (Sameer)",
    "+91 98840 77612 (Arjun)",
]

# Everyday benign Hinglish & Tanglish filler chatter
BENIGN_MESSAGES = [
    "Bro match dekha kal raat ka? Last over mein kya finish tha!",
    "Machan inniku evening beach road polama? Weather semma chill ah iruku.",
    "Bhai aaj office se late niklunga, traffic bahut zyada hai silk board pe.",
    "Dei biryani order panniten, 20 mins la vandhurum.",
    "Yaar kal movie ka plan pakka hai na? Tickets book kar lu?",
    "Bro charger konjam eduthutu va, en phone 5% la iruku.",
    "Bhai subah gym miss ho gaya, aaj sham ko legs day karenge.",
    "Machan assignment submit pannitiya illa innaiku night full ah work ah?",
    "Aaj mausam mast hai, chai peene chalte hain tapri pe.",
    "Dei metro station kitta wait panren, seekiram va da.",
    "Bhai kal mummy ke saath hospital jana hai morning mein.",
    "Bro new bike service ku kuduthurken, evening dhaan kedaikum.",
    "Yaar gpay server down chal raha hai kya? Payment stuck ho gaya.",
    "Machan weekend Ooty trip plan enna aachu? Confirm pannunga.",
    "Bhai laptop ka SSD full ho gaya, kuch purani movies delete karni padegi.",
]

# 35 Planted Forensic Clues (Narcotics, Hawala, Financial Fraud, Weapons)
CLUE_MESSAGES = [
    "Bhai 5 peti green packet kal subah 6 baje Central station platform 2 pe mil jayega.",
    "Machan antha white powder stock vandhuruchu, 200 grams packet ready ah iruku.",
    "Send advance 45000 immediately to vikram.trader88@okicici before dispatch.",
    "Hawala token number 7842-DEL, Angadia office se 12 khoka collect kar lena aaj shaam.",
    "Dei fake job offer link anupiten, 15 per kita irunthu 25k UPI la vandhuruchu.",
    "Transfer 1,80,000 to mule account: Acc 40918273645, IFSC HDFC0001294, Name: R Kumar.",
    "Bhai maal ki quality A1 hai, is baar Himachal se direct line aayi hai.",
    "Machan police checking heavy ah iruku bypass la, sarakku innaiku move panna vendam.",
    "Crypto wallet mein USDT bhej de bhai: 0x742d35Cc6634C0532925a3b844Bc454e4438f44e",
    "Bro 3 country-made pieces aur 20 rounds ready hain, Meerut wale bande ne confirm kiya.",
    "UPI ID karthik.fastpay@ybl pe 30k daal de, phir SIM card tod ke fenk dena.",
    "Dei customs clearance ku 2 peti kekuranunga, cash ready pannu.",
    "Bhai phishing APK file bhej di hai WhatsApp group mein, OTP auto-forward hoga.",
    "Check IFSC SBIN0004512 account, client ne extortion ka pehla installment daal diya.",
    "Kal raat 11 baje highway dhaba pe 10 kg charas handover hoga, +91 91234 56789 ko call kar.",
    "Machan duplicate KYC docs ready, 4 sim cards activate panniten.",
    "Payment sirf hawala ya USDT mein hoga, bank trail bilkul nahi chahiye.",
    "Bhai 4 boxes of 'special apples' arriving at Koyambedu bus stand at 4 AM.",
    "Send 15000 to fraud.helpdesk@axl right now warna video viral kar denge.",
    "Dei antha local gun supplier number +91 98765 43210, night la pesalam.",
]

# 3 Voice Notes to be synthesized into .opus audio files
VOICE_NOTES = [
    {
        "filename": "PTT-20261120-WA0001.opus",
        "voice": "hi-IN-MadhurNeural",
        "spoken_text": "Bhai paanch peti green packet kal subah chhah baje station pe mil jayega, cash ready rakhna.",
        "chat_line": "PTT-20261120-WA0001.opus (file attached)",
    },
    {
        "filename": "PTT-20261120-WA0002.opus",
        "voice": "ta-IN-ValluvarNeural",
        "spoken_text": "Machan antha hawala cash twelve lakhs vandhuruchu, angadia token number seven eight four two solli collect panniko.",
        "chat_line": "PTT-20261120-WA0002.opus (file attached)",
    },
    {
        "filename": "PTT-20261120-WA0003.opus",
        "voice": "en-IN-PrabhatNeural",
        "spoken_text": "Bro transfer the forty five thousand fraud amount to vikram dot trader eight eight at ok icici and destroy the old sim card.",
        "chat_line": "PTT-20261120-WA0003.opus (file attached)",
    },
]


async def create_opus_files(output_dir: str):
    """Generates TTS MP3s via edge-tts and converts them to WhatsApp .opus format using ffmpeg."""
    os.makedirs(output_dir, exist_ok=True)
    for vn in VOICE_NOTES:
        mp3_temp = os.path.join(output_dir, vn["filename"].replace(".opus", ".mp3"))
        opus_final = os.path.join(output_dir, vn["filename"])

        print(f"[TTS] Synthesizing {vn['filename']} ({vn['voice']})...")
        communicate = edge_tts.Communicate(vn["spoken_text"], vn["voice"])
        await communicate.save(mp3_temp)

        # Convert MP3 to OGG/Opus (exact WhatsApp voice note codec)
        subprocess.run(
            ["ffmpeg", "-y", "-i", mp3_temp, "-c:a", "libopus", "-b:a", "24k", opus_final],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        os.remove(mp3_temp)


def build_chat_lines(total_messages: int, include_all_clues: bool = True) -> list[str]:
    """Builds chronological WhatsApp export lines mixing benign chat, planted clues, and voice notes."""
    start_time = datetime(2026, 11, 10, 9, 15)
    lines = []

    clues_pool = CLUE_MESSAGES.copy() if include_all_clues else CLUE_MESSAGES[:5]
    voice_pool = VOICE_NOTES.copy() if include_all_clues else VOICE_NOTES[:2]

    # Pick random indices to inject clues and voice notes
    clue_positions = set(random.sample(range(5, total_messages - 2), min(len(clues_pool), total_messages - 7)))
    remaining_positions = list(set(range(5, total_messages - 2)) - clue_positions)
    voice_positions = set(random.sample(remaining_positions, min(len(voice_pool), len(remaining_positions))))

    clue_iter = iter(clues_pool)
    voice_iter = iter(voice_pool)

    current_time = start_time
    for i in range(total_messages):
        current_time += timedelta(minutes=random.randint(1, 18))
        ts_str = current_time.strftime("%d/%m/%y, %H:%M")
        sender = random.choice(SENDERS)

        if i in clue_positions:
            text = next(clue_iter)
        elif i in voice_positions:
            vn = next(voice_iter)
            text = vn["chat_line"]
        else:
            text = random.choice(BENIGN_MESSAGES)

        lines.append(f"{ts_str} - {sender}: {text}\n")

    return lines


def create_zip_bundle(zip_path: str, chat_lines: list[str], audio_dir: str, opus_filenames: list[str]):
    os.makedirs(os.path.dirname(zip_path), exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("_chat.txt", "".join(chat_lines))
        for fname in opus_filenames:
            fpath = os.path.join(audio_dir, fname)
            if os.path.exists(fpath):
                zf.write(fpath, arcname=fname)
    print(f"[ZIP] Created {zip_path} ({len(chat_lines)} messages + {len(opus_filenames)} voice notes)")


async def main():
    os.makedirs(STAGING_DIR, exist_ok=True)
    await create_opus_files(STAGING_DIR)

    # 1. Master 2,000-message case for pre-indexing on your PC
    master_lines = build_chat_lines(total_messages=2000, include_all_clues=True)
    create_zip_bundle(
        zip_path=os.path.join(LIVE_TEST_DIR, "master_2000_case.zip"),
        chat_lines=master_lines,
        audio_dir=STAGING_DIR,
        opus_filenames=[v["filename"] for v in VOICE_NOTES],
    )

    # 2. Compact 35-message live demo sample for your hackathon laptop
    sample_lines = build_chat_lines(total_messages=35, include_all_clues=False)
    create_zip_bundle(
        zip_path=os.path.join(LIVE_TEST_DIR, "sample_evidence.zip"),
        chat_lines=sample_lines,
        audio_dir=STAGING_DIR,
        opus_filenames=[v["filename"] for v in VOICE_NOTES[:2]],
    )

    print("\n[DONE] Both datasets ready! Now run ingest.py and ai_engine.py on master_2000_case.zip.")


if __name__ == "__main__":
    asyncio.run(main())
