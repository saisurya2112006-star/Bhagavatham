import json
import os
import re
import time
import requests
from bs4 import BeautifulSoup

STATE_FILE = "bhagavatham_state.json"
# Base URL for verse-by-verse Srimad Bhagavatam (neutral/traditional English).
# Update this if you switch to a specific hosted Sri Vaishnava commentary URL.
BASE_URL = "https://vedabase.io/en/library/sb"
WEBHOOK_URL = os.environ.get("BHAGAVATHAM_WEBHOOK_URL")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

SKANDHA_INFO = {
    1: ("Prathama Skandha (Creation)", 0x1E3A8A),       # Deep Blue
    2: ("Dvitīya Skandha (Cosmic Manifestation)", 0x2563EB),
    3: ("Tṛtīya Skandha (Status Quo)", 0x0F766E),
    4: ("Caturtha Skandha (Creation of the Fourth Order)", 0x047857),
    5: ("Pañcama Skandha (The Creative Impetus)", 0x6D28D9),
    6: ("Ṣaṣṭha Skandha (Prescribed Duties)", 0x4338CA),
    7: ("Saptama Skandha (Science of God)", 0xB45309),
    8: ("Aṣṭama Skandha (Withdrawal of Cosmic Creations)", 0x0369A1),
    9: ("Navama Skandha (Liberation)", 0x15803D),
    10: ("Daśama Skandha (The Summum Bonum)", 0xD4AF37),  # Royal Gold for Sri Krishna
    11: ("Ekādaśa Skandha (General History)", 0x7C2D12),
    12: ("Dvādaśa Skandha (The Age of Deterioration)", 0x334155),
}

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
MEANING_LABELS = ("meaning", "translation", "english translation", "purport")
BHASHYA_LABELS = ("commentary", "bhashya", "bhāṣya", "bhagavata-candrika", "sukapakshiyam", "notes", "explanation")
WORD_LABELS = ("word-by-word", "word by word", "synonyms", "padaccheda")


def load_state():
    if not os.path.exists(STATE_FILE):
        return {"skandha": 1, "chapter": 1, "sloka": 1}
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


def clean_line(text):
    text = " ".join(text.split())
    text = re.sub(r"\s+\[(\d+)\]", r"[\1]", text)
    return text.strip()


def chunk_text(text, max_len=3600):
    """Splits long text cleanly at paragraph, sentence, or space boundaries."""
    if not text:
        return []
    chunks = []
    remaining = text.strip()
    while len(remaining) > max_len:
        split_at = remaining.rfind("\n\n", 0, max_len)
        if split_at == -1:
            split_at = remaining.rfind("\n", 0, max_len)
        if split_at == -1:
            split_at = remaining.rfind(". ", 0, max_len)
        if split_at == -1:
            split_at = remaining.rfind(" ", 0, max_len)
        if split_at == -1:
            split_at = max_len
        chunks.append(remaining[:split_at].strip())
        remaining = remaining[split_at:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


def fetch_page(url, retries=3):
    for attempt in range(retries):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return resp.text
        except requests.RequestException as e:
            if attempt == retries - 1:
                raise
            print(f"Fetch retry {attempt + 1}/{retries} for {url}: {e}")
            time.sleep(2 * (attempt + 1))
    return None


def is_label_line(text, keywords):
    low = text.lower().strip(" :–-")
    return any(low == kw or low.startswith(kw + ":") for kw in keywords)


def parse_sloka_html(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "button"]):
        tag.decompose()

    main = soup.find("main") or soup.find("article") or soup.body
    if not main:
        return None

    blocks = []
    for el in main.find_all(["h1", "h2", "h3", "h4", "p", "div", "blockquote"]):
        if el.name == "div" and el.find(["p", "div", "h1", "h2", "h3", "h4", "blockquote"]):
            continue
        txt = clean_line(el.get_text(" ", strip=True))
        if txt and (not blocks or blocks[-1] != txt):
            blocks.append(txt)

    if not blocks:
        return None

    chapter_title = ""
    start_idx = 0
    for i, b in enumerate(blocks):
        if "chapter" in b.lower() or "adhyāya" in b.lower() or "adhaya" in b.lower():
            if len(b) < 120:
                chapter_title = b
        if DEVANAGARI_RE.search(b):
            start_idx = i
            break

    content = blocks[start_idx:]
    sections = {
        "chapter": chapter_title,
        "sanskrit": [],
        "transliteration": [],
        "word_by_word": [],
        "meaning": [],
        "bhashya": [],
    }

    stage = "sanskrit"
    for line in content:
        low = line.lower()
        if (
            any(skip in low for skip in ("all rights reserved", "copyright ©", "previous verse", "next verse"))
            or re.match(r"^chapter\s+\w+\s+text\s+\d+", low)
        ):
            continue



        if is_label_line(line, WORD_LABELS):
            stage = "word_by_word"
            continue
        if is_label_line(line, MEANING_LABELS):
            stage = "meaning"
            continue
        if is_label_line(line, BHASHYA_LABELS):
            stage = "bhashya"
            continue

        has_deva = bool(DEVANAGARI_RE.search(line))
        if stage == "sanskrit":
            if has_deva:
                sections["sanskrit"].append(line)
            else:
                sections["transliteration"].append(line)
                stage = "transliteration"
        elif stage == "transliteration":
            if "=" in line and ";" in line:
                sections["word_by_word"].append(line)
                stage = "word_by_word"
            elif len(line.split()) <= 25 and not line.endswith("."):
                sections["transliteration"].append(line)
            else:
                sections["meaning"].append(line)
                stage = "meaning"
        elif stage == "word_by_word":
            if "=" in line:
                sections["word_by_word"].append(line)
            else:
                sections["meaning"].append(line)
                stage = "meaning"
        elif stage == "meaning":
            if sections["meaning"]:
                sections["bhashya"].append(line)
                stage = "bhashya"
            else:
                sections["meaning"].append(line)
        else:
            sections["bhashya"].append(line)

    return {
        "chapter": sections["chapter"],
        "sanskrit": "\n".join(sections["sanskrit"]).strip(),
        "transliteration": "\n".join(sections["transliteration"]).strip(),
        "word_by_word": "\n\n".join(sections["word_by_word"]).strip(),
        "meaning": "\n\n".join(sections["meaning"]).strip(),
        "bhashya": "\n\n".join(sections["bhashya"]).strip(),
    }

def fetch_bhagavatham_sloka(sk, ch, v):
    url = f"{BASE_URL}/{sk}/{ch}/{v}/"
    html = fetch_page(url)
    if not html:
        return None, url
    parsed = parse_sloka_html(html)
    if not parsed or not (parsed["sanskrit"] or parsed["meaning"]):
        return None, url
    return parsed, url




def send_embed(embed):
    resp = requests.post(WEBHOOK_URL, json={"embeds": [embed]}, timeout=15)
    if resp.status_code == 429:
        retry_after = resp.json().get("retry_after", 2)
        time.sleep(float(retry_after) + 0.5)
        resp = requests.post(WEBHOOK_URL, json={"embeds": [embed]}, timeout=15)
    resp.raise_for_status()
    time.sleep(1.1)


def post_section(heading, text, color, skandha_name, sk, ch, v, url=None, wrap=None):
    if not text:
        return
    chunks = chunk_text(text, max_len=3600)
    total = len(chunks)
    for i, chunk in enumerate(chunks, start=1):
        body = f"{wrap}{chunk}{wrap}" if wrap else chunk
        title = f"{heading}  ({i}/{total})" if total > 1 else heading
        embed = {
            "title": title,
            "description": body,
            "color": color,
            "footer": {
                "text": f"Śrīmad Bhāgavatam • {skandha_name} {sk}.{ch}.{v}"
                + (f" • Part {i} of {total}" if total > 1 else "")
            },
        }
        if url and i == 1:
            embed["url"] = url
        send_embed(embed)


def post_to_discord(data, sk, ch, v, url):
    if not WEBHOOK_URL:
        raise ValueError("BHAGAVATHAM_WEBHOOK_URL secret is not set.")

    skandha_name, theme_color = SKANDHA_INFO.get(sk, (f"Skandha {sk}", 0x1E3A8A))
    subtitle = f"{data['chapter']}\n" if data.get("chapter") else ""

    send_embed({
        "title": f"🪔 Śrīmad Bhāgavatam — {skandha_name} ({sk}.{ch}.{v})",
        "url": url,
        "description": f"{subtitle}━━━━━━━━━━━━━━━━━━━━",
        "color": theme_color,
        "footer": {"text": "Daily Sri Vaishnava Sloka • Read in sequence"},
    })

    post_section("🕉️ Sanskrit Sloka", data["sanskrit"], theme_color, skandha_name, sk, ch, v, wrap="**")
    post_section("🔤 Transliteration", data["transliteration"], 0x2563EB, skandha_name, sk, ch, v, wrap="*")
    post_section("📝 Word-by-Word", data["word_by_word"], 0x0F766E, skandha_name, sk, ch, v)
    post_section("📖 Meaning", data["meaning"], 0x1D4ED8, skandha_name, sk, ch, v)
    post_section("📜 Bhashya / Commentary", data["bhashya"], 0x334155, skandha_name, sk, ch, v)

    print(f"Posted {skandha_name} {sk}.{ch}.{v} successfully.")


def main():
    state = load_state()
    sk, ch, v = state["skandha"], state["chapter"], state["sloka"]

    data, url = fetch_bhagavatham_sloka(sk, ch, v)

    # Auto-rollover: next chapter -> next skandha -> restart at Skandha 1
    if data is None:
        ch, v = ch + 1, 1
        data, url = fetch_bhagavatham_sloka(sk, ch, v)
        if data is None:
            sk, ch, v = sk + 1, 1, 1
            if sk > 12:
                sk = 1
            data, url = fetch_bhagavatham_sloka(sk, ch, v)

    if data is None:
        print(f"Could not fetch Bhagavatham sloka at {url}. State unchanged.")
        return

    post_to_discord(data, sk, ch, v, url)
    save_state({"skandha": sk, "chapter": ch, "sloka": v + 1})


if __name__ == "__main__":
    main()
