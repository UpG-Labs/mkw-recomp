"""Build the native x86-64 Vulkan FSR 4.1.2 provider for the Linux AppImage.

fsr4up-vk (MIT, pinned below) records AMD's FSR 4 dispatches on Linux and embeds
the shaders and weights from the SDK 2.4.0 Vulkan DLL. Rebuild with
`uv run tools/build/fsr4_linux.py` after `uv run tools/build/sysroot.py`.
"""

import shutil
import subprocess
from pathlib import Path

import sysroot as steam_runtime
from dist import DL, ROOT, fetch, unpack_top

REVISION = "bef010431d775de1d07e1145d387798ecf84c47b"
SOURCE = (f"https://codeload.github.com/auz466/fsr4up-vk/tar.gz/{REVISION}",
          "90680d69bcc1da10c876732f5af6c573e7df280cc52a43030de07c2293e4c480", "fsr4up-vk-bef0104.tar.gz")
AMD_DLL = ("https://raw.githubusercontent.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/v2.4.0/"
           "Kits/FidelityFX/signedbin/amd_fidelityfx_upscaler_vk.dll",
           "4a7e895af6e0b615d40a84d59eb8c2b1054ad91cdd0c739567940270d51bdab7")
LIBRARY = "amd_fidelityfx_upscaler_vk.so"


def build(sysroot: Path) -> tuple[Path, Path]:
    DL.mkdir(parents=True, exist_ok=True)
    archive, dll = fetch(*SOURCE), fetch(*AMD_DLL)
    work = ROOT / "build/fsr4up-vk" / REVISION
    src, out = work / "src", work / "obj"
    work.mkdir(parents=True, exist_ok=True)
    if not src.is_dir():
        unpack_top(archive, src)
    # Sniper ships Vulkan headers 1.4.309, before VK_EXT_shader_float8.
    vk_archive = fetch(*steam_runtime.PINS["vulkan-headers"])
    headers = ROOT / "build/fsr4up-vk" / vk_archive.name.removesuffix(".tar.gz")
    if not headers.is_dir():
        unpack_top(vk_archive, headers)
    # Use sniper's C++ headers and libraries as well as its glibc. The player's
    # Vulkan driver and libstdc++ stay system-provided, just as for mkw.
    subprocess.run([
        "cmake", "-S", str(src), "-B", str(out), "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_SYSROOT={sysroot}",
        "-DCMAKE_CXX_COMPILER=clang++", "-DCMAKE_ASM_COMPILER=clang",
        "-DCMAKE_CXX_COMPILER_TARGET=x86_64-linux-gnu", f"-DCMAKE_CXX_COMPILER_EXTERNAL_TOOLCHAIN={sysroot}/usr",
        "-DCMAKE_SHARED_LINKER_FLAGS=-fuse-ld=lld", "-DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=lld",
        f"-DVULKAN_HEADERS_DIR={headers}/include", f'-DCMAKE_CXX_FLAGS=-I"{headers}/include"',
        "-DFSR4UP_BUILD_HARNESS=OFF", "-DFSR4UP_BUILD_HARNESS_EXE=OFF", f"-DFSR4UP_AMD_DLL={dll}",
    ], check=True)
    subprocess.run(["cmake", "--build", str(out), "--target", "fsr4up"], check=True)
    return out / LIBRARY, src


def stage(sysroot: Path, app: Path) -> Path:
    lib, src = build(sysroot)
    target = app / "lib" / LIBRARY
    shutil.copy2(lib, target)
    notices = app / "licenses/fsr4up-vk"
    notices.mkdir()
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copy2(src / name, notices / name)
    return target


if __name__ == "__main__":
    print(build(ROOT / "build/sysroot")[0])
