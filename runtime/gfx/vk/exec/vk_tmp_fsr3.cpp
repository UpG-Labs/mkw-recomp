// Built-in FSR 3.1 upscaling using AMD's MIT SDK 1.1.4. Shared resources, resource wrapping and shader reflection
// follow valentderah/totk-pc-recomp @ 889da4e742729f9d810d0e6cafd20884b11e566b and Revivedx/SavageWindRecomp
// @ bf6146c14c37fee8781a601e5a544b93dff6d75e (licenses in runtime/third_party/FidelityFX).
#include <atomic>
#include <cstdlib>
#include <cstring>
#include <new>
#include <mutex>

#include <FidelityFX/host/backends/vk/ffx_vk.h>
#include <FidelityFX/host/ffx_fsr3upscaler.h>
#include "ffx_shader_blobs.h"
#include "ffx_fsr3upscaler_vk.h"

extern "C" {
#include "cfg.h"
#include "host.h"
#include "platform/platform.h"
#include "vk_temporal.h"
}

namespace {

enum ColorMode { LinearSDR, PerceptualSDR, LinearHDR };
ColorMode pipeline_color;
bool fp16;
std::atomic<int> available{-1};
std::mutex capability_lock;

struct Context {
    FfxFsr3UpscalerContext effect = {};
    FfxInterface api = {};
    void *scratch = nullptr;
    bool effect_live = false, shared_live = false;
    uint32_t shared_id = 0, resources = 0;
    FfxResourceInternal shared[3] = {};
    uint32_t mw, mh, ow, oh;
    ColorMode color;
    unsigned view;
    // At UnregisterResources the SDK advances its ring and frees the views in the NEXT slot.
    uint64_t fences[FFX_MAX_QUEUED_FRAMES] = {};
    unsigned slot = 0;
    uint64_t used = 0, last_frame = 0;
};
// Full screen (view 0), four split-screen views, and one spare context for size/colour changes.
Context *cache[6];
uint64_t ticks;
std::atomic<bool> failed{false};

PFN_vkVoidFunction VKAPI_CALL device_proc(VkDevice dev, const char *name) {
    auto fn = vkGetDeviceProcAddr(dev, name);
    if (!fn && !strcmp(name, "vkGetBufferMemoryRequirements2KHR"))
        return vkGetDeviceProcAddr(dev, "vkGetBufferMemoryRequirements2");
    return fn;
}

void destroy(Context *ctx) {
    if (!ctx) return;
    for (uint32_t i = 0; i < ctx->resources; ++i)
        ctx->api.fpDestroyResource(&ctx->api, ctx->shared[i], ctx->shared_id);
    if (ctx->shared_live) ctx->api.fpDestroyBackendContext(&ctx->api, ctx->shared_id);
    if (ctx->effect_live) ffxFsr3UpscalerContextDestroy(&ctx->effect);
    plat_aligned_free(ctx->scratch);
    delete ctx;
}

void message(FfxMsgType type, const wchar_t *msg) {
    char text[512];
    size_t i = 0;
    for (; msg && msg[i] && i < sizeof(text) - 1; i++) text[i] = msg[i] < 128 ? (char)msg[i] : '?';
    text[i] = 0;
    static unsigned count;
    if (count++ < 40) rt_log("fsr3: %s %s", type == FFX_MESSAGE_TYPE_ERROR ? "error:" : "warning:", text);
}

FfxErrorCode create(Context *ctx, uint32_t mw, uint32_t mh, uint32_t ow, uint32_t oh, ColorMode color) {
    const VkCtx *vk = vk_ctx();
    const size_t count = FFX_FSR3UPSCALER_CONTEXT_COUNT + 1;  // the app owns a context for the three shared images
    size_t size = ffxGetScratchMemorySizeVK(vk->phys, count);
    ctx->scratch = plat_aligned_alloc(size, 256);
    if (!ctx->scratch) return FFX_ERROR_OUT_OF_MEMORY;
    memset(ctx->scratch, 0, size);
    VkDeviceContext device = {vk->device, vk->phys, device_proc};
    FfxFsr3UpscalerContextDescription desc = {};
    auto rc = ffxGetInterfaceVK(&desc.backendInterface, ffxGetDeviceVK(&device), ctx->scratch, size, count);
    if (rc != FFX_OK) return rc;
    desc.flags = FFX_FSR3UPSCALER_ENABLE_DYNAMIC_RESOLUTION;
    if (color == LinearHDR) desc.flags |= FFX_FSR3UPSCALER_ENABLE_HIGH_DYNAMIC_RANGE;
    const char *debug = cfg_get("MKW_FSR3_DEBUG");
    if (debug && *debug && strcmp(debug, "0")) desc.flags |= FFX_FSR3UPSCALER_ENABLE_DEBUG_CHECKING;
    desc.fpMessage = message;
    desc.maxRenderSize = {mw, mh};
    desc.maxUpscaleSize = {ow, oh};
    pipeline_color = color;
    rc = ffxFsr3UpscalerContextCreate(&ctx->effect, &desc);
    if (rc != FFX_OK) return rc;
    ctx->effect_live = true;
    ctx->api = desc.backendInterface;
    FfxFsr3UpscalerSharedResourceDescriptions shared = {};
    rc = ffxFsr3UpscalerGetSharedResourceDescriptions(&ctx->effect, &shared);
    if (rc != FFX_OK) return rc;
    rc = ctx->api.fpCreateBackendContext(&ctx->api, FFX_EFFECT_SHAREDRESOURCES, nullptr, &ctx->shared_id);
    if (rc != FFX_OK) return rc;
    ctx->shared_live = true;
    const FfxCreateResourceDescription *resources[] = {
        &shared.dilatedDepth, &shared.dilatedMotionVectors, &shared.reconstructedPrevNearestDepth
    };
    for (const auto *resource : resources) {
        rc = ctx->api.fpCreateResource(&ctx->api, resource, ctx->shared_id, &ctx->shared[ctx->resources]);
        if (rc != FFX_OK) return rc;
        ++ctx->resources;
    }
    ctx->view = vk_tmp_ffx_view;
    ctx->mw = mw, ctx->mh = mh, ctx->ow = ow, ctx->oh = oh, ctx->color = color;
    rt_log("fsr3: native FSR 3.1 context up to %ux%u -> %ux%u (%s)", mw, mh, ow, oh, color == LinearHDR ? "HDR" : "SDR");
    return FFX_OK;
}

Context *context_for(const VkTmpRes *input, const VkTmpRes *output, ColorMode color) {
    Context **pick = nullptr;
    for (auto &ctx : cache) {
        if (ctx && ctx->view == vk_tmp_ffx_view && ctx->ow == output->w && ctx->oh == output->h && ctx->color == color &&
            ctx->mw >= input->w && ctx->mh >= input->h) return ctx;
        if (!ctx || !pick || (*pick && ctx->used < (*pick)->used)) pick = &ctx;
    }
    if (*pick) {
        // Never wait for a submission from the replay thread. It can depend on the frame being recorded.
        for (auto fence : (*pick)->fences) if (fence && fence > vk_sync_fence_done()) return nullptr;
        destroy(*pick);
    }
    *pick = new (std::nothrow) Context();
    auto rc = *pick ? create(*pick, input->w, input->h, output->w, output->h, color) : FFX_ERROR_OUT_OF_MEMORY;
    if (rc != FFX_OK) {
        rt_log("fsr3: native context creation failed (%#x) at %ux%u", unsigned(rc), output->w, output->h);
        destroy(*pick);
        *pick = nullptr;
        failed = true;
    }
    return *pick;
}

FfxResource image(const VkTmpRes *r, bool output) {
    VkImageCreateInfo ci = {};
    ci.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;
    ci.imageType = VK_IMAGE_TYPE_2D;
    ci.format = r->format;
    ci.extent = {r->w, r->h, 1};
    ci.mipLevels = ci.arrayLayers = 1;
    ci.samples = VK_SAMPLE_COUNT_1_BIT;
    ci.usage = VK_IMAGE_USAGE_SAMPLED_BIT | (output ? VK_IMAGE_USAGE_STORAGE_BIT : 0);
    auto desc = ffxGetImageResourceDescriptionVK(r->image, ci, output ? FFX_RESOURCE_USAGE_UAV : FFX_RESOURCE_USAGE_READ_ONLY);
    return ffxGetResourceVK((void *)r->image, desc, nullptr,
                            output ? FFX_RESOURCE_STATE_UNORDERED_ACCESS : FFX_RESOURCE_STATE_GENERIC_READ);
}

} // namespace

extern "C" FfxErrorCode ffxGetPermutationBlobByIndex(FfxEffect effect, FfxPass pass, FfxBindStage, uint32_t options,
                                                    FfxShaderBlob *out) {
    const auto &table = ffx_fu_blobs[pipeline_color * 2 + (fp16 && (options & (1u << 7)))];
    if (effect != FFX_EFFECT_FSR3UPSCALER || pass >= FFX_FSR3UPSCALER_PASS_COUNT || !table[pass].data)
        return FFX_ERROR_INVALID_ARGUMENT;
    memcpy(out, &table[pass], sizeof *out);  // SDK blob metadata has const fields
    return FFX_OK;
}
extern "C" FfxErrorCode ffxIsWave64(FfxEffect, uint32_t, bool &wave64) {
    wave64 = false;
    return FFX_OK;
}

// This backend has no swapchain. The upscaler never calls this frame generation hook.
FfxErrorCode ffxSetFrameGenerationConfigToSwapchainVK(const FfxFrameGenerationConfig *) { return FFX_ERROR_INVALID_ARGUMENT; }

extern "C" int vk_tmp_fsr3_builtin_available(void) {
    if (failed) return 0;
    if (available >= 0) return available;
    std::lock_guard<std::mutex> lock(capability_lock);
    if (available >= 0) return available;
    const VkCtx *vk = vk_ctx();
    if (!vk) return 1;   // game resolution patches are chosen before device creation
    VkPhysicalDeviceSubgroupProperties subgroup = {};
    subgroup.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES;
    VkPhysicalDeviceProperties2 p = {};
    p.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, p.pNext = &subgroup;
    vkGetPhysicalDeviceProperties2(vk->phys, &p);
    VkPhysicalDeviceVulkan12Features v12 = {};
    v12.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES;
    VkPhysicalDeviceFeatures2 f = {};
    f.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, f.pNext = &v12;
    vkGetPhysicalDeviceFeatures2(vk->phys, &f);
    fp16 = v12.shaderFloat16 && v12.shaderSubgroupExtendedTypes && f.features.shaderInt16;
    const auto &lim = p.properties.limits;
    available = f.features.shaderStorageImageExtendedFormats && f.features.shaderStorageImageWriteWithoutFormat &&
                lim.maxComputeWorkGroupInvocations >= 256 && lim.maxComputeWorkGroupSize[0] >= 256 &&
                (subgroup.supportedStages & VK_SHADER_STAGE_COMPUTE_BIT) &&
                (subgroup.supportedOperations & VK_SUBGROUP_FEATURE_QUAD_BIT);
    if (!available) rt_log("fsr3: device lacks the storage image, subgroup quad or workgroup support for native FSR 3.1");
    return available;
}

extern "C" int vk_tmp_fsr3_builtin_upscale(VkCommandBuffer cb, const VkTmpRes *color, const VkTmpRes *depth,
                                          const VkTmpRes *mv, const VkTmpRes *out, float jx, float jy, int reset,
                                          float frame_ms, float znear, float zfar, float fov_y, int hdr, float sharpness) {
    if (!vk_tmp_fsr3_builtin_available() || !color->w || !color->h || color->w > out->w || color->h > out->h)
        return 0;
    bool linear = color->format == VK_FORMAT_R8G8B8A8_SRGB || color->format == VK_FORMAT_B8G8R8A8_SRGB;
    auto ctx = context_for(color, out, hdr ? LinearHDR : linear ? LinearSDR : PerceptualSDR);
    if (!ctx) return 0;
    unsigned next = (ctx->slot + 1) % FFX_MAX_QUEUED_FRAMES;
    if (ctx->fences[next] && ctx->fences[next] > vk_sync_fence_done()) return 0;
    FfxFsr3UpscalerDispatchDescription d = {};
    d.commandList = ffxGetCommandListVK(cb);
    d.color = image(color, false), d.depth = image(depth, false), d.motionVectors = image(mv, false);
    d.output = image(out, true);
    d.dilatedDepth = ctx->api.fpGetResource(&ctx->api, ctx->shared[0]);
    d.dilatedMotionVectors = ctx->api.fpGetResource(&ctx->api, ctx->shared[1]);
    d.reconstructedPrevNearestDepth = ctx->api.fpGetResource(&ctx->api, ctx->shared[2]);
    d.jitterOffset = {jx, jy};
    d.motionVectorScale = {1.f, 1.f};
    d.renderSize = {color->w, color->h};
    d.upscaleSize = {out->w, out->h};
    d.enableSharpening = sharpness > 0.f;
    d.sharpness = sharpness > 1.f ? 1.f : sharpness;
    d.frameTimeDelta = frame_ms, d.preExposure = 1.f;
    d.cameraNear = znear, d.cameraFar = zfar, d.cameraFovAngleVertical = fov_y;
    d.viewSpaceToMetersFactor = 1.f;
    static const bool debug_view = [] {
        const char *value = cfg_get("MKW_FSR3_VIEW");
        return value && *value && strcmp(value, "0");
    }();
    if (debug_view) d.flags |= FFX_FSR3UPSCALER_DISPATCH_DRAW_DEBUG_VIEW;
    d.reset = reset || !ctx->used || (vk_tmp_ffx_frame && ctx->last_frame + 1 != vk_tmp_ffx_frame);
    ctx->fences[ctx->slot] = vk_tmp_record_fence();
    ctx->slot = next, ctx->used = ++ticks;
    auto rc = ffxFsr3UpscalerContextDispatch(&ctx->effect, &d);
    if (rc != FFX_OK) {
        rt_log("fsr3: native upscale dispatch failed (%#x)", unsigned(rc));
        failed = true;
        return 0;
    }
    ctx->last_frame = vk_tmp_ffx_frame;
    return 1;
}

extern "C" void vk_tmp_fsr3_builtin_shutdown(void) {
    // vk_tmp_shutdown has idled the device, including all the SDK's in-flight frames.
    for (auto &ctx : cache) { destroy(ctx); ctx = nullptr; }
    std::lock_guard<std::mutex> lock(capability_lock);
    available = -1;
    failed = false;
}
