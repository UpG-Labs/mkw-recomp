// Standalone provider registry used by the runtime's public no-swapchain path.
// FidelityFX-SDK v2.4.0 is MIT licensed; see out/licenses in build/ffx.
#include "Kits/FidelityFX/api/internal/ffx_provider.h"
#include "Kits/FidelityFX/framegeneration/fsr3/include/ffx_provider_fsr3framegeneration.h"

#ifdef __linux__
// The public SDK contains the FSR provider. AMD's optional driver-side provider
// registry is Windows-only. Keep ffxQuery and its version override on the same instance.
ffxProvider* GetProvider(ffxStructType_t type, uint64_t id, void* device, ProviderSlot)
{
    auto& provider = ffxProvider_Fsr3FrameGeneration::GetInstance();
    return provider.CanProvide(type) && provider.IsSupported(device) && (!id || id == provider.GetId()) ? &provider : nullptr;
}

uint64_t GetProviderVersions(ffxStructType_t type, void* device, uint64_t capacity, uint64_t* ids, const char** names, ProviderSlot slot)
{
    auto* provider = GetProvider(type, 0, device, slot);
    if (!provider || !capacity) return 0;
    if (ids) ids[0] = provider->GetId();
    if (names) names[0] = provider->GetVersionName();
    return 1;
}
#else
static ffxProvider* const providers[] = {
    &ffxProvider_Fsr3FrameGeneration::GetInstance(),
};

ffxProvider* GetProvider(
    ffxStructType_t descType,
    uint64_t overrideId,
    void* device,
    std::optional<ffxProviderExternal>& extProviderSlot)
{
    return GetProvider(
        descType,
        overrideId,
        device,
        extProviderSlot,
        std::span<ffxProvider* const>(providers));
}

uint64_t GetProviderVersions(
    ffxStructType_t descType,
    void* device,
    uint64_t capacity,
    uint64_t* versionIds,
    const char** versionNames,
    std::optional<ffxProviderExternal>& extProviderSlot)
{
    return GetProviderVersions(
        descType,
        device,
        capacity,
        versionIds,
        versionNames,
        extProviderSlot,
        std::span<ffxProvider* const>(providers));
}
#endif
