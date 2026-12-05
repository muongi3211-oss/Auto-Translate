import os
import zipfile
import io

SOURCE_DIR = "HyperOS_VietHoa_Source"
OUTPUT_MTZ = "HyperOS_VietHoa_v1.mtz"


def pack_sub_module(folder_path):
    """Nén thư mục gói ứng dụng con thành luồng bytes ZIP không đuôi mở rộng."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(folder_path):
            for file in files:
                full_path = os.path.join(root, file)
                rel_path = os.path.relpath(full_path, folder_path)
                zf.write(full_path, rel_path)
    return buf.getvalue()


def build_mtz():
    if not os.path.isdir(SOURCE_DIR):
        raise FileNotFoundError(f"Không tìm thấy thư mục nguồn: {SOURCE_DIR}")

    with zipfile.ZipFile(OUTPUT_MTZ, "w", zipfile.ZIP_STORED) as mtz:
        for item in sorted(os.listdir(SOURCE_DIR)):
            item_path = os.path.join(SOURCE_DIR, item)

            # 1. Đóng gói description.xml
            if os.path.isfile(item_path):
                mtz.write(item_path, item)

            # 2. Đóng gói thư mục preview
            elif item == "preview" and os.path.isdir(item_path):
                for root, _, files in os.walk(item_path):
                    for file in sorted(files):
                        full_path = os.path.join(root, file)
                        rel_path = os.path.relpath(full_path, SOURCE_DIR)
                        mtz.write(full_path, rel_path)

            # 3. Các gói con (com.android.settings, ...) -> nén thành tệp không đuôi
            elif os.path.isdir(item_path):
                module_bytes = pack_sub_module(item_path)
                mtz.writestr(item, module_bytes)

    print(f"Đã đóng gói thành công: {OUTPUT_MTZ} ({os.path.getsize(OUTPUT_MTZ)} bytes)")


if __name__ == "__main__":
    build_mtz()
