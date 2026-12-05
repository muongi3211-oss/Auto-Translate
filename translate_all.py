import os
import re
import json
import time
import glob
import urllib.request
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
from PIL import Image

RAW_DIR = "raw_strings"
SOURCE_DIR = "HyperOS_VietHoa_Source"
CACHE_FILE = "translation_cache.json"
CHUNK_SIZE = 40          # Gộp 40 dòng vào 1 request duy nhất
REQUEST_DELAY = 0.65     # Giới hạn ~1.5 request/giây (an toàn dưới mức 5 req/s của Google)

PLACEHOLDER_RE = re.compile(r'(%(\d+\$)?[-+# 0,(]*\d*(\.\d+)?[a-zA-Z]|\\n|\\t)')

SKIP_PREFIXES = (
    "abc_", "m3_", "material_", "androidx_", "common_google_play_services_",
    "exo_", "firebase_", "gms_", "wallet_", "cast_", "place_", "suw_"
)


def load_cache():
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_cache(cache):
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


def ensure_preview_image():
    preview_dir = os.path.join(SOURCE_DIR, "preview")
    cover_path = os.path.join(preview_dir, "preview_cover_0.jpg")
    if not os.path.exists(cover_path):
        os.makedirs(preview_dir, exist_ok=True)
        img = Image.new("RGB", (1080, 2400), color=(24, 24, 28))
        img.save(cover_path, "JPEG", quality=85)


def protect_placeholders(text):
    tokens = []

    def _repl(match):
        tokens.append(match.group(0))
        return f"[[V{len(tokens) - 1}]]"

    protected = PLACEHOLDER_RE.sub(_repl, text)
    # Đảm bảo mỗi mục chỉ nằm trên 1 dòng duy nhất khi gộp nhóm
    protected = re.sub(r'[\r\n]+', ' ', protected).strip()
    return protected, tokens


def restore_placeholders(text, tokens):
    for idx, tok in enumerate(tokens):
        text = re.sub(rf'\[\[\s*[Vv]\s*{idx}\s*\]\]', lambda _: tok, text)
    text = re.sub(r"(?<!\\)'", r"\'", text)
    return text


def get_full_text(elem):
    return "".join(elem.itertext()).strip()


def should_skip(elem, name, text):
    if elem.get("translatable") == "false":
        return True
    if name.startswith(SKIP_PREFIXES):
        return True
    if not text or text.startswith("@") or text.startswith("http"):
        return True
    if len(text) > 250:
        return True
    if not re.search(r"[a-zA-Z]", text):
        return True
    return False


def call_google_gtx(joined_text):
    """Gửi 1 yêu cầu HTTP POST duy nhất chứa toàn bộ cụm văn bản."""
    url = "https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=vi&dt=t"
    data = urllib.parse.urlencode({"q": joined_text}).encode("utf-8")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
    }

    for attempt in range(4):
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw_json = resp.read().decode("utf-8")
                parsed = json.loads(raw_json)
                return "".join(seg[0] for seg in parsed[0] if seg and seg[0])
        except urllib.error.HTTPError as e:
            if e.code == 429:
                wait_sec = 5 * (attempt + 1)
                print(f"Chạm giới hạn tốc độ (429), tạm nghỉ {wait_sec}s...")
                time.sleep(wait_sec)
            else:
                time.sleep(2)
        except Exception:
            time.sleep(2)
    return None


def translate_lines_safe(lines):
    """Dịch danh sách dòng và tự động chia đôi nếu số dòng trả về bị lệch."""
    if not lines:
        return []

    joined = "\n".join(lines)
    translated_blob = call_google_gtx(joined)
    time.sleep(REQUEST_DELAY)

    if translated_blob is not None:
        out_lines = translated_blob.split("\n")
        if len(out_lines) == len(lines) + 1 and out_lines[-1] == "":
            out_lines.pop()
        if len(out_lines) == len(lines):
            return out_lines

    # Nếu Google gộp/tách nhầm dòng, chia đôi cụm để bảo toàn 100% thứ tự khóa XML
    if len(lines) > 1:
        mid = len(lines) // 2
        return translate_lines_safe(lines[:mid]) + translate_lines_safe(lines[mid:])

    return [translated_blob.replace("\n", " ") if translated_blob else lines[0]]


def process_package(pkg_name, input_xml, cache):
    print(f"\n--- Đang xử lý gói: {pkg_name} ---")
    tree = ET.parse(input_xml)
    root = tree.getroot()

    parsed_items = []
    uncached_map = {}

    for elem in root.findall("string"):
        name = elem.get("name")
        if not name:
            continue
        raw_text = get_full_text(elem)
        if should_skip(elem, name, raw_text):
            continue

        clean_text = raw_text.replace(r"\'", "'").replace(r'\"', '"')
        parsed_items.append((name, clean_text))

        if clean_text not in cache and clean_text not in uncached_map:
            protected, tokens = protect_placeholders(clean_text)
            uncached_map[clean_text] = (protected, tokens)

    uncached_keys = list(uncached_map.keys())
    print(
        f"Chuỗi hợp lệ: {len(parsed_items)} | "
        f"Dịch mới: {len(uncached_keys)} | "
        f"Từ cache: {len(parsed_items) - len(uncached_keys)}"
    )

    for i in range(0, len(uncached_keys), CHUNK_SIZE):
        batch_keys = uncached_keys[i:i + CHUNK_SIZE]
        protected_lines = [uncached_map[k][0] for k in batch_keys]

        translated_lines = translate_lines_safe(protected_lines)

        for orig_key, vi_raw in zip(batch_keys, translated_lines):
            protected_orig, tokens = uncached_map[orig_key]
            text_to_restore = vi_raw.strip() if vi_raw and vi_raw.strip() else protected_orig
            cache[orig_key] = restore_placeholders(text_to_restore, tokens)

        done = min(i + CHUNK_SIZE, len(uncached_keys))
        if done % (CHUNK_SIZE * 5) == 0 or done == len(uncached_keys):
            print(f"Tiến độ {pkg_name}: {done}/{len(uncached_keys)}")

    out_root = ET.Element("MIUI_Theme_Values")
    for name, clean_text in parsed_items:
        vi_final = cache.get(clean_text)
        if vi_final:
            str_elem = ET.SubElement(out_root, "string", {"name": name})
            str_elem.text = vi_final

    out_pkg_dir = os.path.join(SOURCE_DIR, pkg_name)
    os.makedirs(out_pkg_dir, exist_ok=True)
    out_xml_path = os.path.join(out_pkg_dir, "theme_values.xml")

    ET.indent(out_root, space="    ")
    ET.ElementTree(out_root).write(out_xml_path, encoding="utf-8", xml_declaration=True)
    ET.parse(out_xml_path)
    print(f"Đã xuất hợp lệ: {out_xml_path}")


def main():
    ensure_preview_image()
    cache = load_cache()

    xml_files = glob.glob(os.path.join(RAW_DIR, "*", "strings.xml"))
    if not xml_files:
        raise FileNotFoundError(f"Không tìm thấy tệp strings.xml nào trong {RAW_DIR}/")

    for xml_path in sorted(xml_files):
        pkg_name = os.path.basename(os.path.dirname(xml_path))
        process_package(pkg_name, xml_path, cache)
        save_cache(cache)


if __name__ == "__main__":
    main()
