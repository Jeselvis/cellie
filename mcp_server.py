#!/usr/bin/env python3
"""
cellie MCP server — exposes cellie asset generation as Claude tools.

Add to Claude Desktop config (~/Library/Application Support/Claude/claude_desktop_config.json):
    {
      "mcpServers": {
        "cellie": {
          "command": "/path/to/cellie/.venv/bin/python",
          "args": ["/path/to/cellie/mcp_server.py"]
        }
      }
    }
"""

import base64
import json
import sys
from pathlib import Path

import requests
import yaml
from mcp.server.mcpserver import MCPServer
from mcp import types as mct

from generator import ImageGenerator
from prompts import build_prompts
from postprocess import remove_background

mcp = MCPServer("cellie")


def _load_config() -> dict:
    path = Path(__file__).parent / "config.yaml"
    if not path.exists():
        raise RuntimeError(
            "config.yaml not found. Copy config.yaml.example and fill in credentials."
        )
    return yaml.safe_load(path.read_text())


def _make_generator(config: dict) -> ImageGenerator:
    return ImageGenerator(
        api_url=config["api_url"],
        api_key=config["api_key"],
        model=config["model"],
        size=config.get("canvas_size", "1280x720"),
    )


def _run_pipeline(spec: dict, output_path: str = "") -> tuple[str, list[Path]]:
    """Core generation logic. Returns (summary_text, [png_paths])."""
    config = _load_config()
    gen = _make_generator(config)

    scene_name = spec.get("name", "scene")
    out = Path(output_path) if output_path else Path("output") / scene_name
    out.mkdir(parents=True, exist_ok=True)

    layers = sorted(spec.get("layers", []), key=lambda l: l.get("layer", 0))
    prompts = build_prompts(spec)
    for layer in layers:
        if "prompt" in layer:
            prompts[layer["id"]] = layer["prompt"]

    manifest_layers = []
    png_paths = []
    lines = []

    for layer in layers:
        lid = layer["id"]
        layer_num = layer.get("layer", 0)
        is_bg = layer_num == 0

        layer_path = out / f"{lid}.png"
        gen.generate(prompts[lid], layer_path)

        if not is_bg:
            remove_background(layer_path)

        png_paths.append(layer_path)
        manifest_layers.append({
            "id": lid,
            "layer": layer_num,
            "file": f"{lid}.png",
            "transparent": not is_bg,
            "prompt": prompts[lid],
        })
        lines.append(f"layer={layer_num}  {lid}.png  {'transparent' if not is_bg else 'opaque'}")

    manifest = {"scene": scene_name, "layers": manifest_layers}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))

    summary = "\n".join([
        f"Generated {len(layers)} layers → {out}/",
        *lines,
        "manifest.json written",
    ])
    return summary, png_paths


def _images_content(png_paths: list[Path]) -> list[mct.ImageContent]:
    return [
        mct.ImageContent(
            type="image",
            data=base64.b64encode(p.read_bytes()).decode(),
            mimeType="image/png",
        )
        for p in png_paths
    ]


@mcp.tool()
def generate_from_description(description: str, style: str = "", output_path: str = "") -> list:
    """Generate a full layered scene from a plain-text description.

    Uses the configured LLM (Spiral AI) to build the scene spec, then runs
    the cellie pipeline and returns all layer images.

    Args:
        description: Natural language description of the scene and its layers.
        style:       Optional visual style (e.g. 'flat 2D cartoon, warm colours').
                     Defaults to 'photorealistic, cinematic lighting'.
        output_path: Optional output directory. Defaults to output/<scene_name>/.
    """
    config = _load_config()
    api_url = config["api_url"].rstrip("/")
    api_key = config["api_key"]
    llm_model = config.get("llm_model", "openai/gpt-4o-mini")

    system = (
        "You are a scene spec generator for the cellie asset pipeline. "
        "Given a scene description, output ONLY valid JSON — no markdown fences, "
        "no explanation. The JSON must match this schema:\n"
        '{"name": "snake_case_id", "style": "...", "layers": ['
        '{"id": "snake_case_id", "layer": <int>, "description": "..."}]}\n'
        "Layer 0 = opaque background plate. Layers 1–9 = mid/near-ground overlays. "
        "Layer 10+ = foreground occluders. Use 3–6 layers. No characters."
    )
    user_msg = description
    if style:
        user_msg += f"\n\nStyle: {style}"

    resp = requests.post(
        f"{api_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": llm_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_msg},
            ],
            "temperature": 0.7,
        },
        timeout=60,
    )
    resp.raise_for_status()
    spec_json = resp.json()["choices"][0]["message"]["content"].strip()
    spec = json.loads(spec_json)

    summary, png_paths = _run_pipeline(spec, output_path)
    return [mct.TextContent(type="text", text=f"Spec:\n{spec_json}\n\n{summary}")] + _images_content(png_paths)


@mcp.tool()
def generate_scene(spec_json: str, output_path: str = "") -> list:
    """Generate all layer PNGs from a cellie scene spec JSON string.

    Returns a summary and all generated images.

    Args:
        spec_json:   Scene spec as a JSON string.
        output_path: Optional output directory. Defaults to output/<scene_name>/.
    """
    spec = json.loads(spec_json)
    summary, png_paths = _run_pipeline(spec, output_path)
    return [mct.TextContent(type="text", text=summary)] + _images_content(png_paths)


@mcp.tool()
def dry_run(spec_json: str) -> str:
    """Preview the prompts cellie would send for each layer. No API calls made.

    Args:
        spec_json: Scene spec as a JSON string.
    """
    spec = json.loads(spec_json)
    layers = sorted(spec.get("layers", []), key=lambda l: l.get("layer", 0))
    prompts = build_prompts(spec)
    for layer in layers:
        if "prompt" in layer:
            prompts[layer["id"]] = layer["prompt"]

    lines = [f"dry-run: '{spec.get('name', 'scene')}' — {len(layers)} layers\n"]
    for layer in layers:
        lid = layer["id"]
        layer_num = layer.get("layer", 0)
        tag = "[bg]" if layer_num == 0 else "[overlay]"
        override = " [PROMPT OVERRIDE]" if "prompt" in layer else ""
        lines.append(f"layer={layer_num}  {lid}  {tag}{override}")
        lines.append(f"  {prompts[lid]}")
        lines.append("")
    return "\n".join(lines)


@mcp.tool()
def list_scenes() -> str:
    """List all scenes that have been generated (output/ subdirectories with a manifest)."""
    out = Path("output")
    if not out.exists():
        return "No output/ directory found — nothing generated yet."

    scenes = []
    for manifest_path in sorted(out.glob("*/manifest.json")):
        manifest = json.loads(manifest_path.read_text())
        layer_count = len(manifest.get("layers", []))
        scenes.append(f"{manifest['scene']}  ({layer_count} layers)  → {manifest_path.parent}/")

    return "\n".join(scenes) if scenes else "No scenes found in output/."


@mcp.tool()
def read_manifest(scene_name: str) -> str:
    """Return the manifest.json for a generated scene.

    Args:
        scene_name: Name of the scene (matches the output/<scene_name>/ folder).
    """
    path = Path("output") / scene_name / "manifest.json"
    if not path.exists():
        return f"No manifest found at {path}. Has this scene been generated?"
    return path.read_text()


if __name__ == "__main__":
    mcp.run(transport="stdio")
