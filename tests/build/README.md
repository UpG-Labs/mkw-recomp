# tests/build

Build and release tools.

| File | What it checks |
|---|---|
| `test_windeps_unpack.py` | An MSYS2 package member never writes outside `build/win/deps`: a path that climbs out is refused, and ordinary members still unpack |
| `test_release_notes.py` | Prereleases prefer their own section and can fall back to Unreleased. Stable releases still require completed version notes |
