# tools/ffx/provider

The Linux release and the Windows diagnostic build use the same AMD FSR 3.1.6 frame-generation API.
`tools/build/fsr_fg_linux.py` stages the native shared library in the Linux AppImage.
`tools/ffx/builder/build.py --provider` builds the Windows diagnostic DLL.

| File | Purpose |
|---|---|
| `CMakeLists.txt` | Defines the Vulkan shared-library target for Linux and Windows and its pinned source inputs |
| `linux-sdk.patch` | Adapts AMD's pinned SDK sources to compile on Linux |
| `linux.exports` | Limits the Linux shared library's exported symbols to the FidelityFX API |
| `provider_glue.cpp` | Registers the FSR 3.1.6 frame-generation provider |
| `swapchain_stub.cpp` | Fails the unused swapchain entry point cleanly |
