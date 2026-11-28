"""Compile and reflect the built-in FSR 3.1 upscaler's Vulkan shaders for Linux and Windows.

Run python tools/ffx/builder/upscale_shaders.py [glslangValidator] to update the checked-in
header after changing an SDK shader. Requires glslangValidator and spirv-val on PATH.
Based on tools/ffx_shaders.py from valentderah/totk-pc-recomp at
889da4e742729f9d810d0e6cafd20884b11e566b and Revivedx/SavageWindRecomp at
bf6146c14c37fee8781a601e5a544b93dff6d75e (MIT, runtime/third_party/FidelityFX).
"""
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

FU_PASSES = [  # FfxFsr3UpscalerPass order: (shader, sharpening); None: no shader (the deprecated TCR pass)
    ('prepare_inputs_pass', 0), ('luma_pyramid_pass', 0), ('shading_change_pyramid_pass', 0), ('shading_change_pass', 0),
    ('prepare_reactivity_pass', 0), ('luma_instability_pass', 0), ('accumulate_pass', 0), ('accumulate_pass', 1),
    ('rcas_pass', 0), ('debug_view_pass', 0), ('autogen_reactive_pass', 0), None]
FU_DEFS = ['-DFFX_FSR3UPSCALER_OPTION_UPSAMPLE_SAMPLERS_USE_DATA_HALF=0',
           '-DFFX_FSR3UPSCALER_OPTION_ACCUMULATE_SAMPLERS_USE_DATA_HALF=0',
           '-DFFX_FSR3UPSCALER_OPTION_REPROJECT_SAMPLERS_USE_DATA_HALF=1',
           '-DFFX_FSR3UPSCALER_OPTION_POSTPROCESSLOCKSTATUS_SAMPLERS_USE_DATA_HALF=0',
           '-DFFX_FSR3UPSCALER_OPTION_UPSAMPLE_USE_LANCZOS_TYPE=2',
           '-DFFX_FSR3UPSCALER_OPTION_REPROJECT_USE_LANCZOS_TYPE=2',
           '-DFFX_FSR3UPSCALER_OPTION_REPROJECT_CATMULL_ROM_5=1',
           '-DFFX_FSR3UPSCALER_OPTION_LOW_RESOLUTION_MOTION_VECTORS=1',
           '-DFFX_FSR3UPSCALER_OPTION_JITTERED_MOTION_VECTORS=0',
           '-DFFX_FSR3UPSCALER_OPTION_INVERTED_DEPTH=0']

# SPIR-V opcodes / enums used below
OP_NAME, OP_ENTRY, OP_CONSTANT, OP_DECORATE, OP_MEMBER_DECORATE = 5, 15, 43, 71, 72
OP_TYPE_IMAGE, OP_TYPE_SAMPLER, OP_TYPE_ARRAY, OP_TYPE_RUNTIME_ARRAY, OP_TYPE_STRUCT, OP_TYPE_POINTER, OP_VARIABLE = \
    25, 26, 28, 29, 30, 32, 59
DEC_BLOCK, DEC_BUFFER_BLOCK, DEC_NON_WRITABLE, DEC_BINDING, DEC_SET = 2, 3, 24, 33, 34
SC_UNIFORM_CONSTANT, SC_UNIFORM, SC_STORAGE_BUFFER = 0, 2, 12
KINDS = ['cb', 'srv_tex', 'uav_tex', 'srv_buf', 'uav_buf', 'sampler']


def spirv_string(words):
    b = struct.pack('<%dI' % len(words), *words)
    return b[:b.index(0)].decode()


def reflect(spv):
    """{kind: [(name, binding, count, set)]} for the resources the entry point uses"""
    w = struct.unpack('<%dI' % (len(spv) // 4), spv)
    names, deco, mdeco, types, consts, ptrs, vars_, iface = {}, {}, {}, {}, {}, {}, [], set()
    i = 5
    while i < len(w):
        op, n = w[i] & 0xffff, w[i] >> 16
        a = w[i + 1:i + n]
        if op == OP_NAME:
            names[a[0]] = spirv_string(a[1:])
        elif op == OP_ENTRY:
            s = spirv_string(a[2:])
            iface.update(a[2 + (len(s) + 4) // 4:])
        elif op == OP_DECORATE:
            deco.setdefault(a[0], {})[a[1]] = a[2] if len(a) > 2 else True
        elif op == OP_MEMBER_DECORATE:
            mdeco.setdefault(a[0], {}).setdefault(a[1], set()).add(a[2])
        elif op == OP_CONSTANT:
            consts[a[1]] = a[2]
        elif op in (OP_TYPE_IMAGE, OP_TYPE_SAMPLER, OP_TYPE_ARRAY, OP_TYPE_RUNTIME_ARRAY, OP_TYPE_STRUCT):
            types[a[0]] = (op, a[1:])
        elif op == OP_TYPE_POINTER:
            ptrs[a[0]] = a[2]
        elif op == OP_VARIABLE:
            vars_.append((a[1], a[0], a[2]))
        i += n
    out = {k: [] for k in KINDS}
    for v, ptype, sc in vars_:
        d = deco.get(v, {})
        if v not in iface or DEC_BINDING not in d:
            continue
        t, count = ptrs[ptype], 1
        while types.get(t, (0,))[0] == OP_TYPE_ARRAY:
            count *= consts[types[t][1][1]]
            t = types[t][1][0]
        op, args = types[t]
        name = names.get(v) or names.get(t)
        if op == OP_TYPE_STRUCT:
            td = deco.get(t, {})
            members = mdeco.get(t, {})
            ro = len(members) == len(args) and all(DEC_NON_WRITABLE in m for m in members.values())
            if sc == SC_UNIFORM and DEC_BLOCK in td:
                kind = 'cb'
            else:
                kind = 'srv_buf' if ro else 'uav_buf'
        elif op == OP_TYPE_IMAGE:
            kind = 'uav_tex' if args[5] == 2 else 'srv_tex'
        elif op == OP_TYPE_SAMPLER:
            kind = 'sampler'
        else:
            raise SystemExit('unknown resource type for %s' % name)
        out[kind].append((name, d[DEC_BINDING], count, d.get(DEC_SET, 0)))
    for k in KINDS:
        out[k].sort(key=lambda r: r[1])
    return out


def compile_glsl(glslang, src, incs, defs, half=0):
    with tempfile.TemporaryDirectory() as td:
        o = os.path.join(td, 'out.spv')
        cmd = [glslang, '-V', '--target-env', 'vulkan1.2', '-S', 'comp', '-Os', '-DFFX_GLSL=1', '-DFFX_GPU=1',
               '-DFFX_HALF=%d' % half] + defs + ['-I' + i for i in incs] + ['-o', o, src]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            raise SystemExit('%s\n%s%s' % (' '.join(cmd), r.stdout, r.stderr))
        subprocess.run(['spirv-val', '--target-env', 'vulkan1.2', o], check=True)
        with open(o, 'rb') as f:
            return f.read()


def main():
    shader_root = ROOT / "runtime/third_party/FidelityFX"
    sdk = shader_root / 'sdk'
    out = shader_root / 'ffx_fsr3upscaler_vk.h'
    glslang = sys.argv[1] if len(sys.argv) > 1 else 'glslangValidator'
    gpu = sdk / 'include/FidelityFX/gpu'
    shaders = sdk / 'src/backends/vk/shaders/fsr3upscaler'
    blobs = {}  # unique SPIR-V and reflection, shared where SDR/HDR compile identically
    tables = []
    for mode in (0, 1, 2):  # linear SDR, perceptual SDR, linear HDR
        for half in (0, 1):
            passes = []
            for entry in FU_PASSES:
                if entry is None:
                    passes.append(None)
                    continue
                shader, sharpen = entry
                # The SDK's FP16 SpdLoadSourceImageH returns zero and SpdStoreH is empty in both
                # upscaler pyramids. The FP32 implementations read the scene and produce the mip chain.
                pyramid = shader in ('luma_pyramid_pass', 'shading_change_pyramid_pass')
                spv = compile_glsl(glslang, str(shaders / f'ffx_fsr3upscaler_{shader}.glsl'),
                                   [str(gpu), str(gpu / 'fsr3upscaler')],
                                   [*FU_DEFS, f'-DFFX_FSR3UPSCALER_OPTION_HDR_COLOR_INPUT={int(mode == 2)}',
                                    f'-DMKW_FSR3_PERCEPTUAL={int(mode == 1)}',
                                    f'-DFFX_FSR3UPSCALER_OPTION_APPLY_SHARPENING={sharpen}'], 0 if pyramid else half)
                if spv not in blobs:
                    bindings = reflect(spv)
                    if pyramid and not (bindings['srv_tex'] and any(r[0] == 'rw_spd_mip5' for r in bindings['uav_tex'])):
                        raise SystemExit(f'{shader} has no scene input or pyramid output')
                    blobs[spv] = (f'fu_{mode}_{half}_{shader}_{sharpen}', bindings)
                passes.append(blobs[spv])
            tables.append(passes)
    L = ['// Generated by tools/ffx/builder/upscale_shaders.py from the AMD FidelityFX SDK (MIT, see runtime/third_party/FidelityFX/LICENSE.txt).',
         '// Do not edit.', '#pragma once', '#include <stdint.h>', '']
    for spv, (cname, refl) in blobs.items():
        words = struct.unpack('<%dI' % (len(spv) // 4), spv)
        L.append('static const uint32_t %s_spv[%d] = {' % (cname, len(words)))
        for j in range(0, len(words), 12):
            L.append('    ' + ','.join('0x%x' % x for x in words[j:j + 12]) + ',')
        L.append('};')
        for k in KINDS:
            r = refl[k]
            if not r:
                continue
            L.append('static const char *%s_%s_names[] = {%s};' % (cname, k, ', '.join('"%s"' % x[0] for x in r)))
            for f, idx in (('bind', 1), ('count', 2), ('space', 3)):
                L.append('static const uint32_t %s_%s_%s[] = {%s};' % (cname, k, f, ', '.join(str(x[idx]) for x in r)))
        L.append('')

    def blob(cname, refl):  # FfxShaderBlob's fields in order
        f = ['(const uint8_t *)%s_spv' % cname, 'sizeof %s_spv' % cname]
        f += [str(len(refl[k])) for k in KINDS[:5]] + [str(len(refl['sampler'])), '0']
        for k in ['cb', 'srv_tex', 'uav_tex', 'srv_buf', 'uav_buf', 'sampler']:
            if refl[k]:
                f += ['%s_%s_names' % (cname, k)] + ['%s_%s_%s' % (cname, k, x) for x in ('bind', 'count', 'space')]
            else:
                f += ['0'] * 4
        f += ['0'] * 4  # (ray tracing acceleration structures)
        return '    {' + ', '.join(f) + '},'


    L.append('// Table selected by colour mode * 2 + FP16, indexed by FfxFsr3UpscalerPass.')
    L.append('static const FfxShaderBlob ffx_fu_blobs[6][%d] = {' % len(FU_PASSES))
    for passes in tables:
        L.append('  {')
        L.extend(blob(*entry) if entry else '    {},' for entry in passes)
        L.append('  },')
    L.append('};')
    out.write_text('\n'.join(L) + '\n')
    print(f"{out}: {len(blobs)} distinct shaders, {sum(map(len, blobs)) // 1024} KiB of SPIR-V")


if __name__ == '__main__':
    main()
