"""Remove background from generated character/foreground PNGs using rembg."""

import sys
import types
from pathlib import Path


def _stub_pymatting() -> None:
    """Inject a no-op pymatting stub so rembg loads without numba/llvmlite/LLVM.

    rembg imports pymatting at module level but only calls it when
    alpha_matting=True, which we never use. The stub satisfies the import
    without dragging in the full LLVM toolchain.
    """
    if "pymatting" in sys.modules:
        return

    def _raise(*a, **k):
        raise RuntimeError("pymatting stub — alpha_matting=True not supported")

    for mod_name, attr in [
        ("pymatting", None),
        ("pymatting.alpha", None),
        ("pymatting.foreground", None),
        ("pymatting.util", None),
        ("pymatting.alpha.estimate_alpha_cf", "estimate_alpha_cf"),
        ("pymatting.foreground.estimate_foreground_ml", "estimate_foreground_ml"),
        ("pymatting.util.util", "stack_images"),
    ]:
        m = types.ModuleType(mod_name)
        if attr:
            setattr(m, attr, _raise)
        sys.modules[mod_name] = m


def remove_background(image_path: Path) -> None:
    try:
        _stub_pymatting()
        from rembg import remove
        from PIL import Image
    except ImportError:
        print(f"    [warn] rembg/Pillow not installed — skipping bg removal for {Path(image_path).name}")
        return

    path = Path(image_path)
    img = Image.open(path)
    result = remove(img)
    result.save(path)
