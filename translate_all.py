import os
import re
import json
import time
import glob
import xml.etree.ElementTree as ET
from deep_translator import GoogleTranslator
from PIL import Image

RAW_DIR = "raw_strings"
SOURCE_DIR = "HyperOS_VietHoa_Source"
CACHE_FILE = "translation_cache.json"
BATCH_SIZE = 35

translator = GoogleTranslator(source="en", target="vi")
PLACEHOLDER_RE = re.compile(r'(%(\d+\$)?[-+# 0,(]*\d*(\.\d+)?[a-zA-Z]|\\n|\\t)')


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
        print("Đã tạo tự động ảnh preview_cover_0.jpg")


def protect_placeholders(text):
    tokens = []

    def _repl(match):
        tokens.append(match.group(0))
        return f"[[V{len(tokens) - 1}]]"

    return PLACEHOLDER_RE.sub(_repl, text), tokens


def restore_placeholders(text, tokens):
    for idx, tok in enumerate(tokens):
        text = re.sub(rf'\[\[\s*[Vv]\s*{idx}\s*\]\]', lambda _: tok, text)
    text = re.sub(r"(?<!\\)'", r"\'", text)
    return text


def get_full_text(elem):
    return "".join(elem.itertext()).strip()


def should_skip(elem, text):
    if elem.get("translatable") == "false":
        return True
    if not text or text.startswith("@") or text.startswith("http"):
        return True
    if not re.search(r"[a-zA-Z]", text):
        return True
    return False


def process_package(pkg_name, input_xml, cache):
    print(f"\n--- Đang xử lý gói: {pkg_name} ---")
    tree = ET.parse(input_xml)
    root = tree.getroot()

    parsed_items = []
    uncached_map = {}

    for elem in root.findall("string"):
        raw_text = get_full_text(elem)
        if should_skip(elem, raw_text):
            continue
        name = elem.get("name")
        if not name:
            continue
        clean_text = raw_text.replace(r"\'", "'").replace(r'\"', '"')
        parsed_items.append((name, clean_text))

        if clean_text not in cache and clean_text not in uncached_map:
            protected, tokens = protect_placeholders(clean_text)
            uncached_map[clean_text] = (protected, tokens)

    uncached_keys = list(uncached_map.keys())
    print(
        f"Tổng chuỗi: {len(parsed_items)} | "
        f"Dịch mới: {len(uncached_keys)} | "
        f"Từ cache: {len(parsed_items) - len(uncached_keys)}"
    )

    for i in range(0, len(uncached_keys), BATCH_SIZE):
        batch_keys = uncached_keys[i:i + BATCH_SIZE]
        protected_texts = [uncached_map[k][0] for k in batch_keys]

        translated_list = None
        for attempt in range(3):
            try:
                translated_list = translator.translate_batch(protected_texts)
                break
            except Exception as e:
                print(f"Lỗi mạng (thử lại {attempt + 1}/3): {e}")
                time.sleep(3 * (attempt + 1))

        if not translated_list:
            translated_list = protected_texts

        for orig_key, vi_raw in zip(batch_keys, translated_list):
            protected_orig, tokens = uncached_map[orig_key]
            text_to_restore = vi_raw if vi_raw else protected_orig
            cache[orig_key] = restore_placeholders(text_to_restore, tokens)

        print(f"Tiến độ: {min(i + BATCH_SIZE, len(uncached_keys))}/{len(uncached_keys)}")
        time.sleep(0.4)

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

    # Kiểm tra cú pháp XML trước khi đóng gói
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
