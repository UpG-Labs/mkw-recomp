# runtime/third_party

| Folder | What it is |
|---|---|
| `imgui/` | Dear ImGui 1.91.9 (MIT) with its back ends: Vulkan (in-game menu), SDL3 and SDL_Renderer (start screen). Local changes, marked `mkw-recomp:` in `imgui_draw.cpp`: word wrap does not break after a dot or comma followed by a digit, and a line holding right-to-left text is drawn through `GImFontVisualLine` (`ui/menu/ui_bidi.cpp`) |
| `nanosvg/` | `nanosvg.h` and `nanosvgrast.h` from [nanosvg](https://github.com/memononen/nanosvg) @ 239e102e (zlib, its text at the top of each file), unchanged: rasterises the GitHub and Discord marks of the start screen (`ui/launcher/launcher_brand.cpp`) |
| `nxformat/` | `nx_reader.hpp` from [NXFormat](https://github.com/fab918/nxformat) @ 208b815 (MIT, its `LICENSE` beside it), unchanged: the reader of `.nx` dumps, called from `sdk/fs/nx.cpp` |
| `stb/` | `stb_image.h` v2.30 from [stb](https://github.com/nothings/stb) @ 048d2aa5 (MIT or public domain, its license at the end of the file), unchanged: decodes the GameBanana preview pictures (JPEG, PNG) of the Mods page (`ui/launcher/mods_browse.cpp`) |
| `bc7enc/` | `bc7enc.cpp` from [bc7enc_rdo](https://github.com/richgel999/bc7enc_rdo) @ b9438627 (MIT), unchanged; `bc7enc_c.cpp` calls it from C (`vk_texpre.c`) |
| `ffx_sdk/` | The API headers of AMD's FidelityFX SDK 2.4.0 (MIT, its `LICENSE.txt` beside them), unchanged: FSR 3.1/4 upscaling and FSR 3.1 frame generation through AMD's Windows DLLs (`gfx/vk/exec/vk_tmp_ffx.cpp`) |
| `FidelityFX/` | Built-in FSR 3.1, used on Linux and on Windows GPUs with only CPU-visible device-local memory. AMD FidelityFX SDK v1.1.4 upscaler, Vulkan backend and shaders from [TotK Recomp](https://github.com/valentderah/totk-pc-recomp/tree/889da4e742729f9d810d0e6cafd20884b11e566b/runtime/third_party/FidelityFX), via Savage Wind bf6146c1 (MIT notices beside the sources). `tools/ffx/builder/upscale_shaders.py` regenerates the shader tables, including the game's perceptually encoded SDR input. |
