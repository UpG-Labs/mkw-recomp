# tools/ffx/provider_shaders

| File | Purpose |
|---|---|
| `compile_linux.py` | Builds and validates the 26 compute shaders embedded in the native Linux frame-generation provider |
| `typed-storage-images.patch` | Matches fixed-format HLSL storage images to the Vulkan resources allocated by SDK commit `7539ae8b6568ad29ed78a753404351daf3b5cca7` |
| `short-subgroups.patch` | Combines optical-flow block matching scores across the full 64-thread search group on GPUs with fewer than 32 lanes per subgroup |
| `compile_shaders.ps1` | Builds and validates the 25 compute shaders for the Windows diagnostic provider |
| `gen_shader_blobs.py` | Reads SPIR-V disassembly and emits the C++ shader lookup table and Vulkan bindings for the provider |

The Linux release builder supplies the patched FidelityFX v2.4.0 SDK checkout and
embeds the shaders with its frame-interpolation and optical-flow implementations.
To rebuild the shaders separately on x86-64 Linux, install SPIRV-Tools and run
`python tools/ffx/provider_shaders/compile_linux.py PATCHED_SDK OBJECT_DIR`. The
script verifies the pinned Microsoft DXC archive and validates each shader for
Vulkan 1.2. It writes the shader binaries, disassembly and `shader_blobs.cpp` to
the object directory.

The Linux lookup table includes the 11 FP32 frame-interpolation passes, an extra
reconstruction pass for display-resolution motion vectors, and the seven optical
flow passes for each of SDR and HDR. The SDK selects the motion-vector variant
when creating its pipelines and receives the backbuffer transfer function with
each frame. The storage format of the interpolated output is chosen at runtime.

The Windows release build uses the official Vulkan provider and the single
StillTie game-motion-vector shader built by `tools/ffx/builder/build.py`.
