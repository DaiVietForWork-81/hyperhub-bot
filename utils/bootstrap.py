"""
utils/bootstrap.py
Pre-flight Environment & Dependency Bootstrapper.

Tự động kiểm tra và chuẩn bị toàn diện môi trường trước khi bot khởi động:
1. Kiểm tra và tự động cài đặt các thư viện Python từ requirements.txt nếu bị thiếu.
2. Kiểm tra và tự động biên dịch C++ Native Acceleration Engine (cpp_core).
3. Kiểm tra môi trường Node.js (hỗ trợ JavaScript/TypeScript Sandbox).
4. Tự động khởi tạo file .env từ .env.example (nếu chưa có).
5. Tạo sẵn các thư mục cần thiết: data/, logs/, models/, backups/.
"""

import importlib.util
import os
import shutil
import subprocess
import sys

if sys.platform == "win32":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PROJECT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REQUIREMENTS_FILE = os.path.join(PROJECT_DIR, "requirements.txt")
ENV_FILE = os.path.join(PROJECT_DIR, ".env")
ENV_EXAMPLE_FILE = os.path.join(PROJECT_DIR, ".env.example")
CPP_CORE_DIR = os.path.join(PROJECT_DIR, "cpp_core")
BUNDLED_CPP_BIN = os.path.join(PROJECT_DIR, "cpp_core", "compiler", "w64devkit", "bin")
BUNDLED_NODE_BIN = os.path.join(PROJECT_DIR, "bin", "node")
_SUBPROCESS_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0


def setup_bundled_toolchains() -> None:
    """Tự động nạp các toolchain ngôn ngữ nội bộ (C/C++ GCC/G++, Node.js) vào PATH dự án."""
    extra_paths = []
    if os.path.isdir(BUNDLED_CPP_BIN):
        extra_paths.append(BUNDLED_CPP_BIN)
    if os.path.isdir(BUNDLED_NODE_BIN):
        extra_paths.append(BUNDLED_NODE_BIN)

    if extra_paths:
        current_path = os.environ.get("PATH", "")
        os.environ["PATH"] = os.pathsep.join(extra_paths + [current_path])


def _is_module_installed(module_name: str) -> bool:
    """Kiểm tra nhanh xem một module Python đã được cài đặt chưa."""
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, AttributeError, ValueError):
        return False


def check_and_install_python_packages() -> None:
    """
    Kiểm tra danh sách các gói Python cốt lõi.
    Nếu phát hiện thiếu gói nào, tự động gọi pip install -r requirements.txt.
    """
    # Bản đồ kiểm tra: Tên gói -> Module import thực tế
    critical_modules = [
        "discord",
        "sqlalchemy",
        "aiosqlite",
        "aiohttp",
        "pydantic",
        "dotenv",
        "docker",
        "tabulate",
        "psutil",
    ]

    missing = [m for m in critical_modules if not _is_module_installed(m)]

    if missing:
        print("=" * 70)
        print("   📦 PHÁT HIỆN THIẾU THƯ VIỆN PYTHON CẦN THIẾT")
        print("=" * 70)
        print(f"[-] Các module chưa có: {', '.join(missing)}")
        if os.path.isfile(REQUIREMENTS_FILE):
            print("[*] Đang tự động chạy: pip install -r requirements.txt...")
            try:
                subprocess.check_call(
                    [sys.executable, "-m", "pip", "install", "--upgrade", "pip"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                res = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "-r", REQUIREMENTS_FILE],
                    check=True,
                )
                print("[+] Đã tự động cài đặt toàn bộ thư viện Python thành công!")
            except Exception as e:
                print(f"[!] Cảnh báo khi cài đặt pip: {e}")
                print("[!] Bạn có thể thử cài thủ công bằng: pip install -r requirements.txt")
        else:
            print(f"[!] Không tìm thấy file {REQUIREMENTS_FILE}")
    else:
        # Tất cả các gói cơ bản đã có sẵn
        pass


def check_rust_ocr_engine() -> bool:
    """
    Kiểm tra Rust OCR Engine (orbit_ocr_engine) đã được cài đặt chưa.
    Engine này được viết bằng Rust (image + tesseract) và có bindings Python qua pyo3.
    Trả về True nếu đã sẵn sàng, False nếu chưa cài đặt.
    """
    try:
        import orbit_ocr_engine
        print("[+] Rust OCR Engine (orbit_ocr_engine) đã sẵn sàng - OCR tốc độ cao đã kích hoạt.")
        return True
    except ImportError:
        print("[i] Rust OCR Engine (orbit_ocr_engine) chưa cài đặt - Sử dụng Python PIL + Tesseract fallback.")
        return False
    except Exception as e:
        print(f"[!] Lỗi khi kiểm tra Rust OCR Engine: {e}")
        return False


def build_rust_ocr_engine() -> bool:
    """
    Tự động build Rust OCR Engine từ source (nếu có Cargo + toolchain).
    Chỉ chạy khi máy có Rust toolchain (cargo, rustc) và linker.
    """
    import subprocess
    import shutil

    if not shutil.which("cargo"):
        print("[i] Cargo không tìm thấy - Bỏ qua build Rust OCR Engine.")
        return False

    rust_engine_dir = os.path.join(PROJECT_DIR, "..", "rust-ocr-engine")
    if not os.path.isdir(rust_engine_dir):
        print(f"[i] Thư mục Rust OCR Engine không tìm thấy tại: {rust_engine_dir}")
        return False

    try:
        print("[*] Đang build Rust OCR Engine (orbit_ocr_engine)...")
        result = subprocess.run(
            ["cargo", "build", "--release", "--features", "python"],
            cwd=rust_engine_dir,
            capture_output=True,
            text=True,
            timeout=300,
            creationflags=_SUBPROCESS_FLAGS,
        )
        if result.returncode == 0:
            # Copy built library to Python site-packages or project directory
            import glob
            lib_files = glob.glob(os.path.join(rust_engine_dir, "target", "release", "*.dll")) + \
                       glob.glob(os.path.join(rust_engine_dir, "target", "release", "*.so")) + \
                       glob.glob(os.path.join(rust_engine_dir, "target", "release", "*.dylib"))
            if lib_files:
                target_dir = os.path.join(PROJECT_DIR, "Bot", "native")
                os.makedirs(target_dir, exist_ok=True)
                for lib_file in lib_files:
                    shutil.copy2(lib_file, target_dir)
                print("[+] Rust OCR Engine đã build thành công và copy binary.")
                return True
            else:
                print("[!] Build thành công nhưng không tìm thấy binary output.")
                return False
        else:
            print(f"[!] Build Rust OCR Engine thất bại: {result.stderr}")
            return False
    except subprocess.TimeoutExpired:
        print("[!] Build Rust OCR Engine timeout (5 phút).")
        return False
    except Exception as e:
        print(f"[!] Lỗi khi build Rust OCR Engine: {e}")
        return False


def check_nodejs_environment() -> None:
    """
    Kiểm tra Node.js trên hệ thống (phục vụ chạy JavaScript/TypeScript Sandbox) mà không bật cửa sổ cmd.
    """
    node_path = shutil.which("node")
    if node_path:
        try:
            res = subprocess.run(
                [node_path, "-v"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=_SUBPROCESS_FLAGS,
            )
            version = res.stdout.strip() if res.returncode == 0 else ""
            print(f"[+] Phát hiện Node.js ({version}): Sẵn sàng hỗ trợ Sandbox JavaScript/TypeScript.")
        except Exception:
            pass
    else:
        # Không bắt buộc, chỉ log thông tin
        pass


def check_filesystem_and_env() -> None:
    """
    Tạo các thư mục lưu trữ cần thiết và kiểm tra file cấu hình .env.
    """
    for folder in ["data", "logs", "models", "backups"]:
        folder_path = os.path.join(PROJECT_DIR, folder)
        os.makedirs(folder_path, exist_ok=True)

    if not os.path.isfile(ENV_FILE):
        if os.path.isfile(ENV_EXAMPLE_FILE):
            shutil.copyfile(ENV_EXAMPLE_FILE, ENV_FILE)
            print("=" * 70)
            print("   ⚠️  ĐÃ TỰ ĐỘNG KHỞI TẠO FILE CẤU HÌNH .env")
            print("=" * 70)
            print("[!] Đã sao chép .env.example thành .env.")
            print("[!] Vui lòng mở file .env để điền DISCORD_TOKEN trước khi bot có thể kết nối Discord!")
            print("=" * 70)


ORBIT_BOT_REPO_URL = "https://github.com/DaiVietForWork-81/hyperhub-bot.git"


def check_and_apply_git_updates() -> bool:
    """
    Kiểm tra bản cập nhật mới từ repository GitHub (chỉ chạy khi ORBIT_AUTO_GIT_UPDATE=1,
    luôn dùng CREATE_NO_WINDOW để không bao giờ bật cửa sổ cmd/git).
    """
    if os.environ.get("ORBIT_AUTO_GIT_UPDATE") != "1":
        return False

    if os.environ.get("HYPERHUB_UPDATED_RESTARTED") == "1":
        os.environ.pop("HYPERHUB_UPDATED_RESTARTED", None)
        return False

    git_bin = shutil.which("git")
    if not git_bin:
        return False

    dot_git = os.path.join(PROJECT_DIR, ".git")
    if not os.path.exists(dot_git):
        return False

    try:
        remotes_out = subprocess.check_output(
            [git_bin, "remote", "-v"],
            cwd=PROJECT_DIR,
            text=True,
            stderr=subprocess.DEVNULL,
            creationflags=_SUBPROCESS_FLAGS,
        )
        if "origin" not in remotes_out:
            subprocess.run([git_bin, "remote", "add", "origin", ORBIT_BOT_REPO_URL], cwd=PROJECT_DIR, check=True, creationflags=_SUBPROCESS_FLAGS)
        elif "hyperhub-bot" not in remotes_out:
            subprocess.run([git_bin, "remote", "set-url", "origin", ORBIT_BOT_REPO_URL], cwd=PROJECT_DIR, check=True, creationflags=_SUBPROCESS_FLAGS)

        print("[*] Đang kiểm tra cập nhật từ GitHub (Orbit Bot)...", flush=True)
        fetch_res = subprocess.run(
            [git_bin, "fetch", "origin", "main", "--quiet"],
            cwd=PROJECT_DIR,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=12,
            creationflags=_SUBPROCESS_FLAGS,
        )
        if fetch_res.returncode != 0:
            print("[!] Không thể fetch từ GitHub (offline hoặc chưa có kết nối). Tiếp tục khởi động...", flush=True)
            return False

        local_hash = subprocess.check_output(
            [git_bin, "rev-parse", "HEAD"], cwd=PROJECT_DIR, text=True, stderr=subprocess.DEVNULL, creationflags=_SUBPROCESS_FLAGS
        ).strip()
        remote_hash = subprocess.check_output(
            [git_bin, "rev-parse", "origin/main"], cwd=PROJECT_DIR, text=True, stderr=subprocess.DEVNULL, creationflags=_SUBPROCESS_FLAGS
        ).strip()

        ahead_count = int(
            subprocess.check_output(
                [git_bin, "rev-list", "--count", "origin/main..HEAD"],
                cwd=PROJECT_DIR,
                text=True,
                stderr=subprocess.DEVNULL,
                creationflags=_SUBPROCESS_FLAGS,
            ).strip()
        ) or "0"
        behind_count = int(
            subprocess.check_output(
                [git_bin, "rev-list", "--count", "HEAD..origin/main"],
                cwd=PROJECT_DIR,
                text=True,
                stderr=subprocess.DEVNULL,
                creationflags=_SUBPROCESS_FLAGS,
            ).strip()
        ) or "0"

        if behind_count > 0 and ahead_count == 0:
            print("=" * 70, flush=True)
            print("   🔄 PHÁT HIỆN BẢN CẬP NHẬT MỚI TỪ GITHUB (Orbit Bot)", flush=True)
            print(f"      Phiên bản hiện tại : {local_hash[:8]}", flush=True)
            print(f"      Phiên bản mới nhất : {remote_hash[:8]}", flush=True)
            print("=" * 70, flush=True)
            print("[*] Đang tự động kéo bản cập nhật và đồng bộ 100%...", flush=True)

            subprocess.run([git_bin, "merge", "--ff-only", "origin/main"], cwd=PROJECT_DIR, check=False, creationflags=_SUBPROCESS_FLAGS)
            print("[+] Đã đồng bộ mã nguồn mới nhất thành công! Đang khởi động lại Bot...", flush=True)

            new_env = os.environ.copy()
            new_env["HYPERHUB_UPDATED_RESTARTED"] = "1"
            restart_cmd = [sys.executable, "bot.py"] if (not sys.argv or sys.argv[0] == "-c") else [sys.executable] + sys.argv
            subprocess.Popen(restart_cmd, cwd=PROJECT_DIR, env=new_env, creationflags=_SUBPROCESS_FLAGS)
            sys.exit(0)
        else:
            print(f"[+] Bot đã ở phiên bản mới nhất từ GitHub ({local_hash[:8] if local_hash else 'main'}).", flush=True)
    except subprocess.TimeoutExpired:
        print("[!] Hết thời gian chờ kiểm tra cập nhật (mạng chậm). Tiếp tục khởi động...", flush=True)
    except Exception as e:
        print(f"[!] Bỏ qua kiểm tra cập nhật GitHub: {e}", flush=True)

    return False


def run_preflight_checks() -> None:
    """
    Hàm entrypoint thực thi toàn bộ quy trình kiểm tra & tự động chuẩn bị.
    Được gọi ngay dòng đầu tiên của bot.py.
    """
    # 0. Tự động kiểm tra và đồng bộ cập nhật từ GitHub (Orbit Bot)
    check_and_apply_git_updates()

    # 1. Tích hợp Toolchains nội bộ (C++, Node.js)
    setup_bundled_toolchains()

    # 2. Thư mục và file .env
    check_filesystem_and_env()

    # 3. Cài đặt thư viện Python nếu bị thiếu
    check_and_install_python_packages()

    # 4. Biên dịch C++ Native Engine nếu chưa có
    check_and_build_cpp_engine()

    # 5. Build Rust OCR Engine nếu có toolchain
    check_rust_ocr_engine()
    build_rust_ocr_engine()

    # 6. Kiểm tra Node.js
    check_nodejs_environment()