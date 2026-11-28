# Built-in FSR 3.1 upscaler

This subset of AMD's MIT FidelityFX SDK v1.1.4 provides the Vulkan backend, FSR 3.1 upscaler and its GLSL. The source files, compatibility header, aligned scratch allocation, Linux context sizing, memory-type selection and GLSL luma history format come from [TotK Recomp at 889da4e7](https://github.com/valentderah/totk-pc-recomp/tree/889da4e742729f9d810d0e6cafd20884b11e566b/runtime/third_party/FidelityFX), via [Savage Wind at bf6146c1](https://github.com/Revivedx/SavageWindRecomp/tree/bf6146c14c37fee8781a601e5a544b93dff6d75e). Linux and Windows compile the same shaders and backend. Windows selects them on adapters that expose only CPU-visible device-local memory. Only the source files needed by the upscaler and its shader generator are included.

Local edits marked MKW in the SDK convert the game's perceptual SDR scene to linear light for FSR and restore its encoding on output. The linear SDR and HDR shader variants operate on linear samples directly. The host code unwinds Vulkan objects when context, staging or pipeline allocation fails.

The shader table is generated from these sources by `tools/ffx/builder/upscale_shaders.py` with glslangValidator (15.2.0) and checked with spirv-val. Copyright notices and license terms are in `LICENSE.txt`, `LICENSE-SavageWind.txt`, and `LICENSE-TotK.txt`.
