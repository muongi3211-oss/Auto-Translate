import os
import re
import json
import glob
import xml.etree.ElementTree as ET
import argostranslate.package
import argostranslate.translate
from PIL import Image

RAW_DIR = "raw_strings"
SOURCE_DIR = "HyperOS_VietHoa_Source"
CACHE_FILE = "translation_cache.json"

PLACEHOLDER_RE = re.compile(r'(%(\d+\$)?[-+# 0,(]*\d*(\.\d+)?[a-zA-Z]|\\n|\\t)')

SKIP_PREFIXES = (
    "abc_", "m3_", "material_", "androidx_", "common_google_play_services_",
    "exo_", "firebase_", "gms_", "wallet_", "cast_", "place_", "suw_"
)


def setup_offline_translator():
    """Tải và nạp mô hình dịch ngoại tuyến Anh -> Việt (Argos Translate)."""
    installed = argostranslate.translate.get_installed_languages()
    en_lang = next((l for l in installed if l.code == "en"), None)
    vi_lang = next((l for l in installed if l.code == "vi"), None)
    if en_lang and vi_lang:
        trans = en_lang.get_translation(vi_lang)
        if trans:
            print("Đã nạp mô hình dịch Anh -> Việt từ bộ nhớ đệm.")
            return trans

    print("Đang tải gói mô hình dịch ngoại tuyến Anh -> Việt...")
    argostranslate.package.update_package_index()
    available = argostranslate.package.get_available_packages()
    pkg = next((p for p in available if p.from_code == "en" and p.to_code == "vi"), None)
    if not pkg:
        raise RuntimeError("Không tìm thấy gói ngôn ngữ en -> vi trên Argos Translate.")

    argostranslate.package.install_from_path(pkg.download())
    installed = argostranslate.translate.get_installed_languages()
    en_lang = next(l for l in installed if l.code == "en")
    vi_lang = next(l for l in installed if l.code == "vi")
    print("Cài đặt mô hình dịch ngoại tuyến hoàn tất.")
    return en_lang.get_translation(vi_lang)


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
        return f"XZ{len(tokens) - 1}ZX"

    return PLACEHOLDER_RE.sub(_repl, text), tokens


def restore_placeholders(text, tokens, fallback_orig):
    for idx, tok in enumerate(tokens):
        pattern = rf'XZ\s*{idx}\s*ZX'
        if not re.search(pattern, text, flags=re.IGNORECASE):
            # Nếu mô hình dịch làm mất biến định dạng, giữ nguyên bản gốc để tránh lỗi hệ thống
            return re.sub(r"(?<!\\)'", r"\'", fallback_orig)
        text = re.sub(pattern, lambda _: tok, text, flags=re.IGNORECASE)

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


def process_package(pkg_name, input_xml, cache, translator):
    print(f"\n--- Đang xử lý gói: {pkg_name} ---")
    tree = ET.parse(input_xml)
    root = tree.getroot()

    parsed_items = []
    uncached_keys = []
    seen_uncached = set()

    for elem in root.findall("string"):
        name = elem.get("name")
        if not name:
            continue
        raw_text = get_full_text(elem)
        if should_skip(elem, name, raw_text):
            continue

        clean_text = raw_text.replace(r"\'", "'").replace(r'\"', '"')
        parsed_items.append((name, clean_text))

        if clean_text not in cache and clean_text not in seen_uncached:
            seen_uncached.add(clean_text)
            uncached_keys.append(clean_text)

    total_new = len(uncached_keys)
    print(f"Chuỗi hợp lệ: {len(parsed_items)} | Cần dịch mới: {total_new}")

    for idx, orig_text in enumerate(uncached_keys, start=1):
        protected, tokens = protect_placeholders(orig_text)
        try:
            vi_raw = translator.translate(protected)
        except Exception:
            vi_raw = protected

        cache[orig_text] = restore_placeholders(vi_raw, tokens, orig_text)

        if idx % 1000 == 0 or idx == total_new:
            print(f"Tiến độ {pkg_name}: {idx}/{total_new}")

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
    translator = setup_offline_translator()
    cache = load_cache()

    xml_files = glob.glob(os.path.join(RAW_DIR, "*", "strings.xml"))
    if not xml_files:
        raise FileNotFoundError(f"Không tìm thấy tệp strings.xml nào trong {RAW_DIR}/")

    for xml_path in sorted(xml_files):
        pkg_name = os.path.basename(os.path.dirname(xml_path))
        process_package(pkg_name, xml_path, cache, translator)
        save_cache(cache)


if __name__ == "__main__":
    main()
