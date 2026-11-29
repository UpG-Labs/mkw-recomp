"""Compile the production frame-generation rate selector with display/game stubs, without Vulkan or game files.

Why: a 120 fps output target must adapt between 60x2 and 30x4, respect display, swapchain and vendor-provider
limits, retain the full native fallback, and preserve the existing automatic modes, movie bypass and refresh warning.
Usage: uv run pytest tests/runtime/test_framegen.py (or uv run --with ziglang pytest tests/test_framegen.py without a C compiler).
"""

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "runtime/gfx/vk/device/vk_framegen.c"

STUBS = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define VK_FG_MAX 4
enum { VK_TMP_OFF, VK_TMP_DLSS, VK_TMP_FSR3, VK_TMP_FSR4 };
static const char *setting;
static const char *engine;
static int temporal, ffx_available, ngx_generated;
static int iv, room, variable, movie, turbo;
static double hz;
static struct { uint64_t interval, frames; int auto_m; } F;
static int frame_present_interval(void) { return iv; }
static double vk_present_refresh_hz(void) { return hz; }
static int vk_present_ahead_max(void) { return room; }
static int cfg_bool(const char *key) { (void)key; return variable; }
static const char *cfg_value(const char *key) {
    return !strcmp(key, "MKW_FG_ENGINE") ? engine : setting;
}
static int vk_tmp_engine(void) { return temporal; }
static int vk_tmp_ffx_load(void) { return ffx_available; }
static int vk_tmp_ffx_fg_unavailable(void) { return ffx_available < 0; }
static int vk_tmp_ngx_fg_max(void) { return ngx_generated; }
static int turbo_speed(void) { return turbo; }
static int ov_movie_playing(void) { return movie; }
// the selector's measuring gates (MKW_FG_BENCH, MKW_FG_AB=ab), at their defaults: bench on, no A/B
#define RT_KNOB_ON(mode) ((mode) == 2 ? rt_ab() : (mode))
static int rt_ab(void) { return 0; }
static int rt_knob(const char *name, const char *def) { (void)name; return atoi(def); }
static const char *cfg_get(const char *key) { (void)key; return NULL; }
static int frame_logic_hz(void) { return 60; }
typedef struct { uint64_t x[8]; } Cpu;
static struct { uint64_t frames; } gfx_counters;
static void rt_call(Cpu *cpu, uint64_t address, int argc, ...) { (void)cpu; (void)address; (void)argc; }
"""

MAIN = r"""
static void title_decision(int requested_engine, int clean) {
    int phase = race_scene_title_wait_active();
    printf("%d %d\n", phase, fg_title_fallback(requested_engine, phase, clean));
}
int main(int argc, char **argv) {
    if (argc == 3 && !strcmp(argv[1], "title")) {
        int requested = atoi(argv[2]);
        Cpu cpu = {0};
        title_decision(requested, 0);  // TitleWait could not be identified
        gfx_counters.frames = 100;
        title_enter(&cpu);
        title_decision(requested, 0);  // L+R prompt over a moving backdrop
        gfx_counters.frames += 2;
        title_update(&cpu);
        title_decision(requested, 1);  // same phase, a separate HUD is available
        gfx_counters.frames++;
        title_decision(requested, 0);
        title_leave(&cpu);
        title_decision(requested, 0);  // mode select
        title_enter(&cpu);
        title_decision(requested, 0);  // back to title
        gfx_counters.frames += 4;
        title_decision(requested, 0);  // free roam can begin without a leave event
        return 0;
    }
    if (argc != 12) return 2;
    setting = argv[1]; iv = atoi(argv[2]); hz = atof(argv[3]); room = atoi(argv[4]);
    variable = atoi(argv[5]); movie = atoi(argv[6]); turbo = atoi(argv[7]);
    engine = argv[8]; temporal = atoi(argv[9]); ffx_available = atoi(argv[10]); ngx_generated = atoi(argv[11]);
    (void)vk_tmp_ffx_load();
    F.frames = 1; F.interval = (uint64_t)(game_ticks() * (1e9 / 60.0)) + 1;
    int fallback;
    int selected = mult_choice(&fallback);
    printf("%d %d %d %d %d\n", selected, fallback, vk_fg_uneven(), provider_made(1, 3), provider_made(0, 3));
    return 0;
}
"""


def compile_probe(directory: Path, name: str, source: str) -> Path:
    cc = shutil.which("clang") or shutil.which("cc") or shutil.which("gcc")
    command = [cc] if cc else []
    if not command:
        zig = shutil.which("zig")
        spec = importlib.util.find_spec("ziglang")
        if not zig and spec and spec.origin:
            zig = str(Path(spec.origin).parent / ("zig.exe" if os.name == "nt" else "zig"))
        if not zig:
            pytest.skip("no C compiler (use uv run --with ziglang pytest tests/test_framegen.py)")
        command = [zig, "cc"]
    c = directory / f"{name}.c"
    c.write_text(source, encoding="utf-8")
    exe = directory / f"{name}.exe"
    libm = [] if os.name == "nt" else ["-lm"]
    subprocess.run([*command, "-std=c11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe), *libm], check=True)
    return exe


@pytest.fixture(scope="module")
def selector(tmp_path_factory: pytest.TempPathFactory) -> Path:
    src = SRC.read_text(encoding="utf-8")
    first, last = "static int game_ticks(void)", "// MKW_FG_DUMP="
    assert first in src and last in src, "frame-generation selector moved: update this harness"
    scene = (ROOT / "runtime/core/boot/race_scene.c").read_text(encoding="utf-8")
    title = scene[scene.index("#define TITLE_UNKNOWN") : scene.index("int race_scene_on(void)")]
    return compile_probe(
        tmp_path_factory.mktemp("framegen"), "selector", STUBS + title + src[src.index(first) : src.index(last)] + MAIN
    )


@pytest.mark.parametrize("engine", [0, 1, 2], ids=["native", "dlss", "fsr"])
def test_title_fallback(selector: Path, engine: int) -> None:
    output = subprocess.check_output([str(selector), "title", str(engine)], text=True)
    decisions = [tuple(map(int, line.split())) for line in output.splitlines()]
    fsr = int(engine == 2)
    assert decisions == [(-1, 0), (1, fsr), (1, 0), (1, fsr), (0, 0), (1, fsr), (0, 0)]


def test_presented_hud_capture(tmp_path: Path) -> None:
    """A same-size floating-point scene pass is not the player's final HDR10 picture."""
    temporal = (ROOT / "runtime/gfx/vk/exec/vk_temporal.c").read_text(encoding="utf-8")
    header = (ROOT / "runtime/gfx/vk/exec/vk_temporal.h").read_text(encoding="utf-8")
    pictures = header[header.index("typedef struct VkTmpPic {") : header.index("int vk_tmp_hl_select(")]
    start = temporal.index("int vk_tmp_hl_select(")
    select = temporal[start : temporal.index("static int retarget_wanted(", start)]
    types = r"""
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#define VK_NULL_HANDLE 0
enum { VK_FORMAT_UNDEFINED = 0, VK_TMP_OFF = 0, HL_WINDOW_IMAGES = 4 };
typedef uintptr_t VkImage, VkImageView;
typedef unsigned VkFormat;
typedef struct { VkImage image; VkFormat format; unsigned width, height; } VkTexImage;
"""
    state = r"""
static struct { int engine; } T = {1};
static int hl_wanted(void) { return 1; }
static const char *cfg_get(const char *key) { (void)key; return NULL; }
static void rt_log(const char *format, ...) { (void)format; }
static struct {
    int next_window, seen_scene;
    uint64_t scene_frame, snap_frame;
    VkImage window[HL_WINDOW_IMAGES];
    VkTmpPic last_present, snap;
    VkTmpHudCapture capture[HL_WINDOW_IMAGES + 1];
} HL;
"""
    main = r"""
int main(void) {
    enum { HDR10 = 64, B10G11R11 = 122 };
    const VkTmpPic presented = {.img = 21, .fmt = HDR10, .w = 1600, .h = 900};
    const VkTmpHudCapture valid = {.frame = 8, .target = 21,
        .clean = {.img = 42, .fmt = HDR10, .w = 1600, .h = 900}};
    const VkTmpHudCapture scene_pass = {.frame = 8, .target = 22,
        .clean = {.img = 43, .fmt = B10G11R11, .w = 1600, .h = 900}};
    VkTmpPic result = {.img = 999};
    VkTmpHudCapture candidates[2] = {valid, scene_pass};
    assert(vk_tmp_hl_select(8, &presented, candidates, 2, &result));
    assert(result.img == 42 && result.fmt == HDR10 && result.w == 1600 && result.h == 900);
    candidates[0] = scene_pass;
    candidates[1] = valid;
    assert(vk_tmp_hl_select(8, &presented, candidates, 2, &result) && result.img == 42);

    result.img = 999;
    assert(!vk_tmp_hl_select(8, &presented, candidates, 0, &result));
    assert(!vk_tmp_hl_select(8, &presented, &scene_pass, 1, &result));
    assert(!vk_tmp_hl_select(9, &presented, &valid, 1, &result));
    VkTmpHudCapture wrong = valid;
    wrong.target = scene_pass.target;
    assert(!vk_tmp_hl_select(8, &presented, &wrong, 1, &result));
    wrong = valid;
    wrong.clean.fmt = B10G11R11;
    assert(!vk_tmp_hl_select(8, &presented, &wrong, 1, &result));
    wrong = valid;
    wrong.clean.w--;
    assert(!vk_tmp_hl_select(8, &presented, &wrong, 1, &result));
    wrong = valid;
    wrong.clean.h--;
    assert(!vk_tmp_hl_select(8, &presented, &wrong, 1, &result));
    wrong = valid;
    wrong.clean.img = VK_NULL_HANDLE;
    assert(!vk_tmp_hl_select(8, &presented, &wrong, 1, &result));
    assert(result.img == 999);

    // An unconfirmed HDR intermediate cannot arm menu detection. A genuine
    // present can arm it, and a switch of format invalidates that evidence.
    VkTexImage window = {.image = 21, .format = HDR10, .width = 1600, .height = 900};
    HL.capture[0] = scene_pass;
    VkTmpHudFrame hud = vk_tmp_hl_present(8, &window);
    assert(!hud.clean.img && !hud.ui);
    HL.capture[1] = valid;
    hud = vk_tmp_hl_present(8, &window);
    assert(hud.clean.img == 42 && !hud.ui);
    hud = vk_tmp_hl_present(9, &window);
    assert(!hud.clean.img && hud.ui);
    window.format = B10G11R11;
    hud = vk_tmp_hl_present(10, &window);
    assert(!hud.clean.img && !hud.ui);
    // A race frame that samples the upscaled scene still runs FG even when its
    // HUD-free intermediate cannot be used. A following 2D-only frame pauses it.
    HL.scene_frame = 11;
    hud = vk_tmp_hl_present(11, &window);
    assert(!hud.clean.img && !hud.ui);
    hud = vk_tmp_hl_present(12, &window);
    assert(!hud.clean.img && hud.ui);
    HL.scene_frame = 13;
    hud = vk_tmp_hl_present(13, &window);
    assert(!hud.clean.img && !hud.ui);
    // The direct-to-window frame is clean only if no later pass sampled it.
    window.format = HDR10;
    HL.capture[HL_WINDOW_IMAGES] = valid;
    HL.capture[HL_WINDOW_IMAGES].frame = 14;
    hud = vk_tmp_hl_present(14, &window);
    assert(hud.clean.img == 42 && !hud.ui);
    HL.scene_frame = 14;
    hud = vk_tmp_hl_present(14, &window);
    assert(!hud.clean.img && !hud.ui);
    HL.capture[0] = HL.capture[HL_WINDOW_IMAGES];
    HL.capture[0].clean.img = 77;
    hud = vk_tmp_hl_present(14, &window);
    assert(hud.clean.img == 77 && !hud.ui);
    return 0;
}
"""
    subprocess.run([str(compile_probe(tmp_path, "hud_capture", types + pictures + state + select + main))], check=True)


@pytest.mark.parametrize(
    ("mode", "iv", "hz", "room", "vrr", "movie", "turbo", "engine", "temporal", "ffx", "ngx", "expected"),
    [
        ("120", 1, 120, 4, 0, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),
        ("120", 2, 120, 4, 0, 0, 1, "flow", 0, 0, 0, (4, 4, 0)),
        ("120", 1, 240, 4, 0, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),  # target stays 120 faster
        ("120", 2, 240, 4, 0, 0, 1, "flow", 0, 0, 0, (4, 4, 0)),
        ("120", 1, 119.88, 4, 0, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),
        ("120", 2, 119.88, 4, 0, 0, 1, "flow", 0, 0, 0, (4, 4, 0)),
        ("120", 1, 60, 4, 0, 0, 1, "flow", 0, 0, 0, (1, 1, 0)),  # a 60 Hz panel cannot show more
        ("120", 2, 59.94, 4, 0, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),
        ("120", 1, 144, 4, 0, 0, 1, "flow", 0, 0, 0, (2, 2, 1)),
        ("120", 1, 144, 4, 1, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),
        ("120", 2, 120, 2, 0, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),  # two swapchain slots
        ("120", 2, 120, 1, 0, 0, 1, "flow", 0, 0, 0, (1, 1, 0)),
        ("120", 3, 120, 4, 0, 0, 1, "flow", 0, 0, 0, (4, 4, 1)),  # 4x: 20 -> 80
        ("120", 4, 120, 4, 0, 0, 1, "flow", 0, 0, 0, (4, 4, 0)),  # 15 -> 60
        ("120", 1, 0, 4, 0, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),  # unknown display rate
        ("120", 0, 120, 4, 0, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),
        ("120", 1, 120, 4, 0, 1, 1, "flow", 0, 0, 0, (0, 0, 0)),
        ("120", 1, 120, 4, 0, 0, 2, "flow", 0, 0, 0, (0, 0, 0)),
        ("off", 1, 120, 4, 0, 0, 1, "flow", 0, 0, 0, (0, 0, 0)),
        ("off", 1, 120, 4, 0, 0, 1, "fsr3", 1, 0, 0, (0, 0, 0)),
        ("120", 1, 120, 4, 0, 1, 1, "fsr3", 1, 0, 0, (0, 0, 0)),
        ("120", 1, 120, 4, 0, 0, 2, "dlss", 2, 0, 3, (0, 0, 0)),
        ("auto", 1, 240, 4, 0, 0, 1, "flow", 0, 0, 0, (4, 4, 0)),
        ("auto", 2, 60, 4, 0, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),
        ("auto", 1, 75, 4, 0, 0, 1, "flow", 0, 0, 0, (1, 1, 0)),
        ("auto", 1, 144, 4, 1, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),
        ("2", 1, 120, 4, 0, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),
        ("3", 2, 60, 4, 0, 0, 1, "flow", 0, 0, 0, (3, 3, 1)),
        ("4", 2, 120, 2, 0, 0, 1, "flow", 0, 0, 0, (2, 2, 0)),
        ("120", 2, 119.88, 4, 0, 0, 1, "fsr3", 2, 1, 0, (2, 4, 0)),   # one generated frame
        ("120", 2, 119.88, 4, 0, 0, 1, "fsr3", 2, 0, 0, (2, 4, 0)),   # evaluate failure: native fallback
        ("120", 2, 119.88, 4, 0, 0, 1, "fsr3", 0, 1, 0, (4, 4, 0)),   # no temporal inputs: native
        ("120", 2, 119.88, 4, 0, 0, 1, "fsr3", 1, 0, 0, (2, 4, 0)),   # DLSS SR + FSR FG
        ("120", 2, 120, 4, 0, 0, 1, "fsr3", 3, 1, 0, (2, 4, 0)),      # FSR 4 SR + FSR 3.1 FG
        ("120", 2, 120, 4, 0, 0, 1, "fsr3", 3, -1, 0, (4, 4, 0)),     # same SR, FG provider unavailable
        ("auto", 2, 90, 4, 0, 0, 1, "fsr3", 2, 1, 0, (1, 3, 0)),       # capped 2x would judder
        ("auto", 3, 60, 4, 0, 0, 1, "fsr3", 2, -1, 0, (3, 3, 0)),  # known unavailable: native 20 to 60 Hz
        ("auto", 2, 90, 4, 0, 0, 1, "flow", 0, 0, 0, (3, 3, 0)),       # native 3x still fits
        ("auto", 2, 90, 4, 1, 0, 1, "fsr3", 1, 0, 0, (2, 3, 0)),       # VRR cap
        ("3", 2, 90, 4, 0, 0, 1, "fsr3", 2, 1, 0, (2, 3, 1)),
        ("120", 2, 240, 4, 0, 0, 1, "dlss", 1, 0, 1, (2, 4, 0)),       # Ada one generated
        ("120", 2, 240, 4, 0, 0, 1, "dlss", 1, 0, 2, (3, 4, 1)),
        ("120", 2, 240, 4, 0, 0, 1, "dlss", 1, 0, 3, (4, 4, 0)),       # Blackwell three generated
        ("120", 2, 240, 4, 0, 0, 1, "dlss", 1, 0, 9, (4, 4, 0)),       # capability clamp
        ("120", 2, 240, 4, 0, 0, 1, "dlss", 2, 0, 1, (2, 4, 0)),       # FSR SR + DLSS FG
        ("120", 2, 240, 4, 0, 0, 1, "dlss", 1, 0, 0, (4, 4, 0)),       # unavailable: native fallback
        ("auto", 2, 90, 4, 0, 0, 1, "dlss", 1, 0, 1, (1, 3, 0)),       # capped 2x would judder
        ("auto", 2, 120, 4, 0, 0, 1, "dlss", 1, 0, 2, (2, 4, 0)),      # choose within capped 3x
    ],
)
def test_output_rate(
    selector: Path,
    mode: str,
    iv: int,
    hz: float,
    room: int,
    vrr: int,
    movie: int,
    turbo: int,
    engine: str,
    temporal: int,
    ffx: int,
    ngx: int,
    expected: tuple[int, int, int],
) -> None:
    args = [
        str(selector),
        mode,
        str(iv),
        str(hz),
        str(room),
        str(vrr),
        str(movie),
        str(turbo),
        engine,
        str(temporal),
        str(ffx),
        str(ngx),
    ]
    out = subprocess.run(args, capture_output=True, text=True, check=True)
    assert tuple(map(int, out.stdout.split())) == (*expected, 1, 3)
