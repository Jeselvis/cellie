# cellie

Generates layered PNG assets for 2D animation scenes from a JSON spec. Each layer becomes one PNG — opaque background plate or transparent overlay — ready for a compositor to stack.

**cellie does not composite.** It produces assets only.

---

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

cp config.yaml.example config.yaml   # fill in api_url / api_key / model

python cellie.py example_spec.json --dry-run   # preview prompts, no API calls
python cellie.py example_spec.json             # generate assets
python cellie.py example_spec.json --output ./assets/my_scene
```

## Config (`config.yaml`)

```yaml
api_url:          https://api.spiral.ai/v1   # OpenAI-compatible image endpoint
api_key:          YOUR_API_KEY
model:            openai/gpt-image-1
background_size:  "1280x720"                 # 16:9 for bg + foreground layers
character_size:   "768x1024"                 # portrait for character sprites
```

## Scene spec

```json
{
  "name":  "bar_scene_01",
  "style": "south park paper cutout, 2D flat, warm colours",
  "depth_plan": "camera at table height; open floor 0-5ft; counter at 6ft; back wall at 20ft; city windows at 30ft",
  "constraints": [
    "NO people, NO characters — room completely empty",
    "no tall centerpieces or obstructions in mid-frame zone"
  ],
  "layers": [
    { "id": "sky",       "layer": 0,  "description": "night city through bar windows, mahogany walls, neon signs" },
    { "id": "back_wall", "layer": 1,  "description": "bar wall with backlit liquor shelves and neon signs" },
    { "id": "counter",   "layer": 10, "mode": "direct", "description": "bar counter near edge, dark wood, full frame width" }
  ]
}
```

| Field | Required | Notes |
|---|---|---|
| `name` | no | output folder name, defaults to filename stem |
| `style` | no | visual style prepended to every layer prompt |
| `depth_plan` | no | camera-POV depth description — sets spatial grammar for the whole scene |
| `constraints` | no | list of what must be absent/true in every layer (empty space, no obstructions) |
| `layers[].id` | yes | filename stem for the output PNG |
| `layers[].layer` | yes | z-order; 0 = opaque bg, 1+ = transparent overlay |
| `layers[].description` | yes | what to generate at this depth plane |
| `layers[].mode` | no | `direct` forces Seedream/FLUX generation; `reference` forces Qwen extraction. Default: global reference mode |
| `layers[].prompt` | no | full prompt override — skips auto-generation entirely |

### Layer depth zones

| Layer # | Zone | Prompt role |
|---|---|---|
| 0 | Background | Opaque full-frame scene plate |
| 1–4 | Mid-ground | Floating scene elements, middle distance |
| 5–9 | Near-ground | Close to camera, above floor |
| 10+ | Foreground | Closest to camera, occludes characters |

## Output

```
output/<scene_name>/
  sky.png           opaque background plate
  back_wall.png     transparent overlay (bg stripped)
  counter.png       transparent overlay (bg stripped)
  manifest.json     layer map for the compositor
```

---

## How it works

```mermaid
flowchart TD
    A([scene_spec.json]) --> B[cellie.py\nparse spec + config]
    B --> C{dry-run?}
    C -->|yes| D[print prompts\nno API calls]
    C -->|no| E[sort layers\nby z-order]

    E --> F[prompts.py\nbuild_prompts]
    F --> G{prompt\noverride in spec?}
    G -->|yes| H[use spec prompt]
    G -->|no| I[auto-build prompt\nstyle + desc + depth zone\n+ exclusions from other layers]
    H --> J
    I --> J

    J[generator.py\nPOST /v1/images/generations] --> K{response\nformat?}
    K -->|b64_json| L[decode base64\nsave PNG]
    K -->|url| M[download image\nsave PNG]

    L --> N{layer 0?}
    M --> N
    N -->|yes — bg plate| O[keep opaque\nno postprocess]
    N -->|no — overlay| P[postprocess.py\nrembg strips background\ntransparent PNG]

    O --> Q{more layers?}
    P --> Q
    Q -->|yes| J
    Q -->|no| R[write manifest.json\nlayer map for compositor]
    R --> S([output/scene_name/\n*.png + manifest.json])
```

---

## Files

| File | Role |
|---|---|
| `cellie.py` | CLI entry point, orchestrates the pipeline |
| `generator.py` | HTTP client — OpenAI images API compatible |
| `prompts.py` | Builds layer prompts from spec fields + depth zones |
| `postprocess.py` | rembg wrapper — strips bg from non-zero layers |
| `config.yaml` | Credentials + model config (gitignored) |
| `config.yaml.example` | Template |
| `example_spec.json` | Sample scene spec |
