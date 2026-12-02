#!/usr/bin/env python3
"""
cellie — generate layered environment cell assets from a scene spec.

Each layer in the spec becomes one PNG. Opaque layers are full-frame plates.
Transparent layers have their background stripped via rembg, ready to overlay.

The z-order in the spec tells compositors where to slot characters between layers.

Pipeline (reference mode, default):
  1. Generate an establishing shot — one coherent full-scene image that acts as
     the visual ground truth for style, perspective, and lighting.
  2. Generate each layer using the establishing shot as a reference image so all
     layers belong to the same visual world.

Usage:
    python cellie.py <scene_spec.json>
    python cellie.py <scene_spec.json> --output ./my_assets
    python cellie.py <scene_spec.json> --dry-run      # print prompts, no API calls
    python cellie.py <scene_spec.json> --no-reference  # skip establishing shot
"""

import json
import sys
import yaml
from pathlib import Path

from generator import ImageGenerator
from prompts import build_prompts, build_establishing_prompt, layer_uses_reference
from postprocess import remove_background


def load_config() -> dict:
    path = Path(__file__).parent / "config.yaml"
    if not path.exists():
        sys.exit(
            "config.yaml not found.\n"
            "Copy config.yaml.example → config.yaml and fill in api_url / api_key / model."
        )
    return yaml.safe_load(path.read_text())


def main() -> None:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)

    spec_path = Path(args[0])
    if not spec_path.exists():
        sys.exit(f"Spec not found: {spec_path}")

    dry_run = "--dry-run" in args
    no_reference = "--no-reference" in args
    output_override = None
    if "--output" in args:
        output_override = Path(args[args.index("--output") + 1])

    spec = json.loads(spec_path.read_text())
    config = load_config()

    reference_mode = not no_reference

    gen = ImageGenerator(
        api_url=config["api_url"],
        api_key=config["api_key"],
        model=config["model"],
        size=config.get("canvas_size", "1280x720"),
        provider=config.get("provider", "fal"),
        layer_model=config.get("layer_model", "alibaba/qwen-image-3/edit"),
    )

    scene_name = spec.get("name", spec_path.stem)
    out = output_override or (Path("output") / scene_name)
    out.mkdir(parents=True, exist_ok=True)

    layers = sorted(spec.get("layers", []), key=lambda l: l.get("layer", 0))
    prompts = build_prompts(spec, reference_mode=reference_mode)

    for layer in layers:
        if "prompt" in layer:
            prompts[layer["id"]] = layer["prompt"]

    if dry_run:
        mode = "reference" if reference_mode else "direct"
        print(f"cellie dry-run: '{scene_name}' — {len(layers)} layers ({mode} mode)\n")
        if reference_mode:
            print(f"[establishing shot]")
            print(f"  {build_establishing_prompt(spec)}\n")
        for layer in layers:
            lid = layer["id"]
            layer_num = layer.get("layer", 0)
            tag = "[bg]" if layer_num == 0 else "[overlay]"
            override = " [PROMPT OVERRIDE]" if "prompt" in layer else ""
            print(f"layer={layer_num}  {lid}  {tag}{override}")
            print(f"  {prompts[lid]}")
            print()
        return

    mode_label = "reference mode" if reference_mode else "direct mode"
    print(f"cellie: '{scene_name}' — {len(layers)} layers ({mode_label}) → {out}/")

    # Phase 1: establishing shot (reference mode only)
    establishing_prompt = build_establishing_prompt(spec) if reference_mode else None
    establishing_url: str | None = None
    if reference_mode:
        print("  [establishing shot]")
        print(f"  PROMPT: {establishing_prompt}")
        establishing_path = out / "_establishing.png"
        gen.generate(establishing_prompt, establishing_path)
        establishing_url = gen.last_url
        print(f"         → {establishing_path.name}")

    # Phase 2: generate each layer
    native_transparency = config.get("native_transparency", True)
    manifest_layers = []
    prompt_log = {
        "scene": scene_name,
        "model": config["model"],
        "layer_model": config.get("layer_model", "alibaba/qwen-image-3/edit"),
        "reference_mode": reference_mode,
        "establishing": {"prompt": establishing_prompt, "file": "_establishing.png"} if establishing_prompt else None,
        "layers": [],
    }

    for layer in layers:
        lid = layer["id"]
        layer_num = layer.get("layer", 0)
        is_bg = layer_num == 0

        use_reference = layer_uses_reference(layer, reference_mode) and establishing_url is not None
        print(f"  [layer={layer_num}] {lid}  ({'ref' if use_reference else 'direct'})")
        print(f"  PROMPT: {prompts[lid]}")
        layer_path = out / f"{lid}.png"

        if use_reference:
            gen.generate(prompts[lid], layer_path, reference_url=establishing_url)
            if not is_bg:
                print(f"         removing background…")
                remove_background(layer_path)
        else:
            gen.generate(prompts[lid], layer_path, transparent=not is_bg and native_transparency)
            if not is_bg and not native_transparency:
                print(f"         removing background…")
                remove_background(layer_path)

        manifest_layers.append({
            "id": lid,
            "layer": layer_num,
            "file": f"{lid}.png",
            "transparent": not is_bg,
            "prompt": prompts[lid],
        })
        prompt_log["layers"].append({
            "id": lid,
            "layer": layer_num,
            "file": f"{lid}.png",
            "mode": "reference" if use_reference else "direct",
            "model": config.get("layer_model") if use_reference else config["model"],
            "prompt": prompts[lid],
        })

    manifest = {
        "scene": scene_name,
        "spec": str(spec_path),
        "reference_mode": reference_mode,
        "establishing_prompt": establishing_prompt,
        "layers": manifest_layers,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (out / "_prompts.json").write_text(json.dumps(prompt_log, indent=2))

    print(f"\nDone.")
    for entry in manifest_layers:
        flag = " (transparent)" if entry["transparent"] else " (opaque)"
        print(f"  {out}/{entry['file']}  layer={entry['layer']}{flag}")
    print(f"  {out}/manifest.json")


if __name__ == "__main__":
    main()
