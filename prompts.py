"""
Build image generation prompts for environment layers from a scene spec.

Two modes:
  - Direct (no reference): each layer prompted independently with exclusions.
  - Reference (establishing shot first): layers prompted to extract/isolate
    their element from the visual world established by the reference image.
    This ensures consistent perspective, lighting, and style across all layers.

Layer zones:
  Layer 0    — opaque full-frame background plate
  Layer 1–4  — mid-ground elements (middle distance)
  Layer 5–9  — near-ground elements (close to camera)
  Layer 10+  — foreground elements (closest to camera, occludes characters)
"""

_DEPTH_ZONES = [
    (0,   0,   "full scene background plate, far distance"),
    (1,   4,   "mid-ground element, middle distance"),
    (5,   9,   "near-ground element, close to camera, above floor level"),
    (10, 999,  "foreground element, closest to camera, bottom portion of frame"),
]


def _depth_label(layer_num: int) -> str:
    for lo, hi, label in _DEPTH_ZONES:
        if lo <= layer_num <= hi:
            return label
    return "scene element"


def build_establishing_prompt(spec: dict) -> str:
    """Full-scene prompt for the intermediate establishing shot.

    This image is not an output layer — it is a visual ground truth that
    all layer generations reference to ensure consistent perspective, lighting,
    and style across the full layer stack.

    depth_plan defines the spatial stage from camera POV — explicit depth planes
    that ensure layers extract cleanly and stack correctly when composited.
    """
    style = spec.get("style", "photorealistic, high detail, cinematic lighting")
    layers = spec.get("layers", [])
    constraints = spec.get("constraints", [])
    depth_plan = spec.get("depth_plan", "")
    elements = "; ".join(l["description"] for l in sorted(layers, key=lambda l: l.get("layer", 0)))

    parts = [style + "."]
    if depth_plan:
        parts.append(f"SPATIAL LAYOUT — camera POV depth planes: {depth_plan}.")
    parts.append(f"Complete scene showing all elements at their correct depth: {elements}.")
    parts.append("No people, no characters. Full 16:9 frame. Consistent lighting throughout.")
    if constraints:
        parts.append("COMPOSITOR CONSTRAINTS: " + "; ".join(constraints) + ".")

    return " ".join(parts)


_DEPTH_SPATIAL = {
    (0,  0):   None,  # background — no spatial constraint needed
    (1,  4):   "positioned in the middle distance of the frame, not in the foreground, not at the very bottom edge",
    (5,  9):   "positioned in the lower-middle area of the frame, above the floor level",
    (10, 999): "anchored to the very bottom edge of the frame, filling full frame width, element is cropped at the top — only the top surface and near edge visible, as if camera is sitting behind it",
}


def _depth_spatial(layer_num: int) -> str | None:
    for (lo, hi), label in _DEPTH_SPATIAL.items():
        if lo <= layer_num <= hi:
            return label
    return None


def build_layer_prompt_with_reference(style: str, layer: dict, all_layers: list, spec: dict = {}) -> str:
    """Prompt for extracting a single layer from the visual world of the reference image.

    The reference image (establishing shot) is passed as image_urls to the model.
    The prompt instructs the model to isolate only this layer's element while
    matching the reference's perspective, lighting, and style exactly.
    """
    num = layer.get("layer", 0)
    desc = layer["description"]
    depth = _depth_label(num)
    spatial = _depth_spatial(num)

    others = [l["description"] for l in all_layers if l["id"] != layer["id"]]
    exclusions = "; ".join(others) if others else None

    constraints = spec.get("constraints", [])
    depth_plan = spec.get("depth_plan", "")

    if num == 0:
        parts = [
            f"Using the reference image as the visual guide for style, perspective, and lighting: "
            f"{style}, {desc}.",
        ]
        if depth_plan:
            parts.append(f"Depth planes: {depth_plan}.")
        parts += [
            "Background environment plate only — remove all foreground props and furniture.",
            "Keep walls, ceiling, floor, windows, and distant environment.",
            "No people, no characters. Full 16:9 frame, opaque.",
        ]
        if constraints:
            parts.append("COMPOSITOR CONSTRAINTS: " + "; ".join(constraints) + ".")
        return " ".join(parts)

    parts = [
        "Animation production compositing layer:",
        "Using the reference image as the visual guide for style, perspective, and lighting:",
        f"isolate and extract ONLY this specific element: {desc}.",
        f"It is a {depth}.",
    ]
    if spatial:
        parts.append(spatial + ".")
    parts += [
        "Match the reference image's exact style, lighting angle, colour palette, and perspective.",
        "Show ONLY this single element — no background environment, no other props.",
        "Plain white background behind the isolated element.",
        "Clean hard edges, ready to composite over a background.",
        "No people, no characters.",
    ]
    if exclusions:
        parts.append(f"Do NOT include any of these elements (they belong to other layers): {exclusions}.")
    if constraints:
        parts.append("COMPOSITOR CONSTRAINTS — must be satisfied: " + "; ".join(constraints) + ".")

    return " ".join(parts)


def build_layer_prompt(style: str, layer: dict, all_layers: list, spec: dict = {}) -> str:
    """Standalone layer prompt (no reference image). Used for direct mode and dry-run."""
    num = layer.get("layer", 0)
    desc = layer["description"]
    depth = _depth_label(num)
    constraints = spec.get("constraints", [])
    depth_plan = spec.get("depth_plan", "")

    others = [l["description"] for l in all_layers if l["id"] != layer["id"]]
    exclusions = "; ".join(others) if others else None

    if num == 0:
        base = f"{style}, {desc}, {depth}, no people, no characters, empty location, 16:9 aspect ratio"
        if depth_plan:
            base += f". Depth planes: {depth_plan}"
    elif num >= 10:
        # Foreground occluders: photorealistic camera-POV surface, full width.
        # No animation framing here — keep photorealistic rendering intact.
        base = (
            f"{style}, {desc}. "
            "Camera POV: positioned directly behind this surface looking into the scene. "
            "Element spans the full width of the frame. "
            "Only the top edge and near surface is visible — element is cropped at the top, "
            "as if the camera is resting on or just behind it. "
            "Transparent background above the surface. "
            "No people, no characters."
        )
    else:
        base = (
            f"{style}, {desc}, {depth}, "
            "isolated on plain white background, no people, no characters, 16:9 aspect ratio"
        )

    if exclusions and num < 10:
        base += f", do not include: {exclusions}"
    if constraints:
        base += ". COMPOSITOR CONSTRAINTS — must be satisfied: " + "; ".join(constraints)
    return base


def layer_uses_reference(layer: dict, global_reference_mode: bool) -> bool:
    """Per-layer mode resolution. Spec can override with mode: direct or mode: reference."""
    override = layer.get("mode")
    if override == "direct":
        return False
    if override == "reference":
        return True
    return global_reference_mode


def build_prompts(spec: dict, reference_mode: bool = False) -> dict:
    """Build all layer prompts.

    reference_mode=True: prompts instruct the model to extract each layer
    from the visual reference (establishing shot). Per-layer mode: direct
    overrides this for specific layers (e.g. foreground occluders).

    reference_mode=False: standalone prompts with text exclusions only.
    """
    style = spec.get("style", "photorealistic, high detail, cinematic lighting")
    layers = spec.get("layers", [])

    return {
        layer["id"]: (
            build_layer_prompt_with_reference(style, layer, layers, spec)
            if layer_uses_reference(layer, reference_mode)
            else build_layer_prompt(style, layer, layers, spec)
        )
        for layer in layers
    }
