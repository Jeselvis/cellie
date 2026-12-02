# cellie

Generates layered animation cell assets from a JSON scene spec.
Talks to an OpenAI-compatible image API to produce background, character sprites,
and foreground PNGs. Output folder handed to a separate compositor.

cellie does NOT composite. It produces assets only.

## Usage

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

cp config.yaml.example config.yaml   # fill in api_url / api_key / model

python cellie.py example_spec.json --dry-run       # preview prompts, no API calls
python cellie.py example_spec.json                 # generate assets
python cellie.py my_scene.json --output ./assets/my_scene
```

## Output structure

```
output/<scene_name>/
  background.png        full-frame scene plate, no characters
  characters/
    <name>.png          isolated character sprite, transparent background (rembg)
  foreground.png        foreground element(s), transparent background (rembg)
  manifest.json         layer map — tells compositor what files exist and their role
```

## Scene spec (JSON)

```json
{
  "name":   "scene_id",
  "style":  "visual style passed to every layer prompt (default: photorealistic)",
  "layers": [
    {
      "id":          "sky",
      "layer":       0,
      "description": "full background plate — opaque, sets the scene"
    },
    {
      "id":          "back_wall",
      "layer":       1,
      "description": "mid-ground environment element — transparent PNG"
    },
    {
      "id":          "counter",
      "layer":       10,
      "description": "foreground element, occludes characters — transparent PNG",
      "prompt":      "optional: full prompt override, replaces auto-generated prompt"
    }
  ]
}
```

**layer 0** = opaque background plate (no rembg).  
**layer > 0** = transparent overlay (rembg removes background after generation).  
Gap numbers allowed — compositor slots characters between layers by their own z-values.

## Layer stack (for compositors)

```
layer 0   <id>.png   opaque, full-frame scene plate
layer 1+  <id>.png   transparent PNG, composited in layer order
                     ↑ characters from another system slot in here
layer 10+ <id>.png   foreground transparent PNG, occludes character bases
```

## Config (config.yaml)

```yaml
api_url:          https://api.example.com
api_key:          YOUR_API_KEY
model:            gpt-image-1
background_size:  "1280x720"
character_size:   "768x1024"
```

Sizes passed directly to the API — use values your endpoint accepts.

## Files

```
cellie.py         CLI entry point
generator.py      HTTP image API client (OpenAI images/generations compatible)
prompts.py        converts scene spec fields → layer-specific prompts
postprocess.py    rembg wrapper — strips bg from character + foreground PNGs
config.yaml       credentials (gitignored)
config.yaml.example  template
example_spec.json    sample scene spec
requirements.txt
build-log.md      decisions + learnings
```

## Key design decisions

- **No compositing here** — cellie is asset generation only; compositor is a separate concern
- **manifest.json** written alongside assets so the compositor can discover layers without
  knowing cellie's internal naming conventions
- **Two image sizes** — background/foreground at landscape (16:9), characters at portrait
  (3:4) so full-body sprites aren't squashed; compositor scales to fit
- **rembg on character + foreground** — backgrounds auto-stripped; background plate stays
  opaque
- **OpenAI images API shape** — `POST /v1/images/generations`, `response_format: b64_json`;
  falls back to URL download if API returns a URL instead
