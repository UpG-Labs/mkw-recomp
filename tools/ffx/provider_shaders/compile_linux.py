"""Build embedded SPIR-V for the Linux FSR 3.1.6 frame-generation provider.

Run python tools/ffx/provider_shaders/compile_linux.py PATCHED_SDK OBJECT_DIR on x86-64
Linux. The release builder supplies the SDK tree, including MKW's stationary-vector fix.
The build host needs spirv-val and spirv-dis from SPIRV-Tools.
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "build"))
from dist import DL, fetch  # noqa: E402
from gen_shader_blobs import DISPLAY_MV_PASS, FI_FILES, OF_FILES  # noqa: E402

DXC_NAME = "linux_dxc_2026_09_28.x86_x64.tar.gz"
DXC_URL = f"https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.9.2609/{DXC_NAME}"
DXC_SHA256 = "96faadc7f5c282d2ffda49804beb4c3ee38127bc252b723234e3c5cdf7aa39a1"


def build(sdk: Path, work: Path) -> Path:
    """Return the generated shader_blobs.cpp for a patched FidelityFX v2.4.0 checkout."""
    work = work.resolve()
    root = sdk.resolve() / "Kits/FidelityFX"
    shaders = root / "framegeneration/fsr3/internal/shaders"
    for tool in ("spirv-val", "spirv-dis"):
        if not shutil.which(tool):
            raise RuntimeError(f"{tool} missing: install SPIRV-Tools on the build host")

    DL.mkdir(parents=True, exist_ok=True)
    archive = fetch(DXC_URL, DXC_SHA256)
    dxc_dir = work / "dxc"
    with tarfile.open(archive) as tar:
        tar.extractall(
            dxc_dir,
            members=[tar.getmember("./" + name) for name in ("bin/dxc", "lib/libdxcompiler.so", "lib/libdxil.so")],
            filter="data",
        )
    flags = [
        str(dxc_dir / "bin/dxc"),
        "-spirv",
        "-fvk-use-dx-layout",
        "-fspv-use-unknown-image-format",
        "-T",
        "cs_6_6",
        "-E",
        "CS",
        "-WX",
        "-O3",
        "-fspv-target-env=vulkan1.2",
        "-DFFX_GPU=1",
        "-DFFX_HLSL=1",
        "-DFFX_HALF=0",
    ]
    for register, base in (("t", 0), ("u", 64), ("b", 128), ("s", 320)):
        flags.extend([f"-fvk-{register}-shift", str(base), "0"])
    for inc in (
        root / "api/internal/gpu",
        root / "framegeneration/fsr3/include",
        root / "framegeneration/fsr3/include/gpu",
        shaders,
    ):
        flags.extend(["-I", str(inc)])

    sdr = work / "render-mv"
    hdr = work / "hdr-flow"
    display = work / "display-mv"
    for folder in (sdr, hdr, display):
        folder.mkdir(parents=True, exist_ok=True)
    fi = [
        "-DFFX_FRAMEINTERPOLATION_OPTION_INVERTED_DEPTH=0",
        "-DFFX_FRAMEINTERPOLATION_OPTION_JITTERED_MOTION_VECTORS=0",
    ]
    jobs = [(stem, sdr, [*fi, "-DFFX_FRAMEINTERPOLATION_OPTION_LOW_RES_MOTION_VECTORS=1"]) for stem in FI_FILES]
    jobs.append((DISPLAY_MV_PASS, display, [*fi, "-DFFX_FRAMEINTERPOLATION_OPTION_LOW_RES_MOTION_VECTORS=0"]))
    for stem in OF_FILES:
        jobs.append((stem, sdr, ["-DFFX_OPTICALFLOW_OPTION_HDR_COLOR_INPUT=0"]))
        jobs.append((stem, hdr, ["-DFFX_OPTICALFLOW_OPTION_HDR_COLOR_INPUT=1"]))

    def compile_pass(job: tuple[str, Path, list[str]]) -> None:
        stem, folder, defines = job
        out = folder / f"{stem}.spv"
        subprocess.run([*flags, *defines, "-Fo", out, shaders / f"{stem}.hlsl"], check=True)
        subprocess.run(["spirv-val", "--target-env", "vulkan1.2", out], check=True)
        subprocess.run(["spirv-dis", "--raw-id", out, "-o", out.with_suffix(".spv.spvasm")], check=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(compile_pass, jobs))
    dest = work / "shader_blobs.cpp"
    subprocess.run(
        [
            sys.executable,
            HERE / "gen_shader_blobs.py",
            "--spv-dir",
            sdr,
            "--hdr-spv-dir",
            hdr,
            "--display-mv-spv",
            display / f"{DISPLAY_MV_PASS}.spv",
            "--output",
            dest,
        ],
        check=True,
    )
    return dest


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(build(Path(sys.argv[1]), Path(sys.argv[2])))
