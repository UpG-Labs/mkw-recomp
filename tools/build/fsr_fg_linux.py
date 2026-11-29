"""Build AMD's native FSR 3.1.6 frame generator for the x86-64 AppImage.

Run `uv run tools/build/fsr_fg_linux.py` after sysroot.py. Requires Clang, CMake,
Ninja, Git and SPIRV-Tools. The SDK, miniz and shader compiler are pinned.
"""

import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from dist import DL, ROOT, fetch

FFX = ROOT / "tools/ffx"
sys.path.insert(0, str(FFX))
from builder import build as sdk  # noqa: E402
from provider_shaders import compile_linux  # noqa: E402

WORK = ROOT / "build/fsr-fg-linux"
LIBRARY = "amd_fidelityfx_framegeneration_vk.so"


def sdk_source() -> tuple[Path, Path]:
    """Apply release patches in a disposable checkout, leaving the pinned download pristine."""
    WORK.mkdir(parents=True, exist_ok=True)
    upstream = WORK / "upstream"
    if not upstream.exists():
        with tempfile.TemporaryDirectory(dir=WORK) as temp:
            checkout = Path(temp) / "sdk"
            sdk.ensure_sdk(checkout, sdk.SDK_COMMIT)
            checkout.rename(upstream)
    if sdk.output(["git", "-C", upstream, "rev-parse", "HEAD"]) != sdk.SDK_COMMIT:
        raise RuntimeError(f"unexpected FidelityFX SDK revision in {upstream}")
    patches = [FFX / "patches/fsr3-1-6-vulkan.patch", FFX / "provider_shaders/typed-storage-images.patch",
               FFX / "provider_shaders/short-subgroups.patch", FFX / "provider/linux-sdk.patch"]
    digest = hashlib.sha256(sdk.SDK_COMMIT.encode())
    for patch in patches:
        digest.update(patch.read_bytes())
    src = WORK / ("src-" + digest.hexdigest()[:16])
    if not src.is_dir():
        with tempfile.TemporaryDirectory(dir=WORK) as temp:
            target = Path(temp) / "src"
            # The complete SDK includes gigabytes of unrelated assets. Copy the clean
            # sparse inputs used by the provider. The shader patches apply in order.
            status = sdk.output(["git", "-C", upstream, "status", "--porcelain", "--untracked-files=all", "--", *sdk.SDK_PATHS])
            if status:
                raise RuntimeError(f"unexpected changes in cached SDK {upstream}: {status}")
            for folder in sdk.SDK_PATHS:
                shutil.copytree(upstream / folder, target / folder)
            subprocess.run(["git", "-C", target, "init", "-q"], check=True)
            for patch in patches:
                subprocess.run(["git", "-C", target, "apply", patch], check=True)
            target.rename(src)
    return src, upstream


def build(sysroot: Path) -> tuple[Path, Path, Path]:
    sysroot = sysroot.resolve()
    src, upstream = sdk_source()
    DL.mkdir(parents=True, exist_ok=True)
    archive = fetch(sdk.MINIZ_URL, sdk.MINIZ_SHA256)
    miniz = WORK / f"miniz-{sdk.MINIZ_VERSION}"
    sdk.safe_extract(archive, miniz)
    blob = compile_linux.build(src, WORK / "obj-shaders")
    obj = WORK / "cmake-linux"
    subprocess.run([
        "cmake", "-S", FFX / "provider", "-B", obj, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
        f"-DCMAKE_SYSROOT={sysroot}", "-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++",
        "-DCMAKE_C_COMPILER_TARGET=x86_64-linux-gnu", "-DCMAKE_CXX_COMPILER_TARGET=x86_64-linux-gnu",
        f"-DCMAKE_C_COMPILER_EXTERNAL_TOOLCHAIN={sysroot}/usr", f"-DCMAKE_CXX_COMPILER_EXTERNAL_TOOLCHAIN={sysroot}/usr",
        "-DCMAKE_SHARED_LINKER_FLAGS=-fuse-ld=lld", "-DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=lld",
        f"-DMKW_FFX_SDK_ROOT={src}", f"-DMKW_FFX_GENERATED={blob}", f"-DMKW_FFX_MINIZ_ROOT={miniz}",
        f"-DMKW_FFX_VULKAN_INCLUDE={sysroot}/usr/include",
        f"-DMKW_FFX_VULKAN_LIBRARY={sysroot}/usr/lib/x86_64-linux-gnu/libvulkan.so",
        f"-DMKW_FFX_COMPAT={ROOT}/runtime/third_party/FidelityFX/ffx_compat.h",
    ], check=True)
    subprocess.run(["cmake", "--build", obj], check=True)
    return obj / LIBRARY, upstream, miniz


def stage(sysroot: Path, app: Path) -> Path:
    library, upstream, miniz = build(sysroot)
    target = app / "lib" / LIBRARY
    shutil.copy2(library, target)
    notices = app / "licenses/fsr3fg"
    notices.mkdir(parents=True, exist_ok=True)
    (notices / "FidelityFX-LICENSE.txt").write_text(sdk.sdk_license(upstream), encoding="utf-8")
    shutil.copy2(miniz / "LICENSE", notices / "miniz-LICENSE.txt")
    return target


if __name__ == "__main__":
    print(build(ROOT / "build/sysroot")[0])
