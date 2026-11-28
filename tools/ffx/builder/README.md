# tools/ffx/builder

| File | Purpose |
|---|---|
| `build.py` | Builds the production game-field SPIR-V from the pinned SDK, [`../patches/`](../patches/README.md) and DXC; `--provider` builds the diagnostic provider from [`../provider/`](../provider/README.md) and [`../provider_shaders/`](../provider_shaders/README.md) |

Usage and outputs: [`../README.md`](../README.md).

`upscale_shaders.py` regenerates `runtime/third_party/FidelityFX/ffx_fsr3upscaler_vk.h` from the vendored AMD GLSL. Run `python tools/ffx/builder/upscale_shaders.py` with glslangValidator and spirv-val on PATH. It checks every permutation against Vulkan 1.2 and deduplicates identical modules. Linux and Windows runtime builds use the checked-in header. Windows selects those shaders for GPUs that expose only CPU-visible device-local memory.
