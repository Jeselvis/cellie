# cellie — Build Log

---

## Initial build — Dec 2026

### What was built

Five-file Python tool. Scene spec (JSON) → image API calls → folder of layered PNGs.

```
cellie.py        CLI, orchestrates generation + writes manifest.json
generator.py     HTTP client, OpenAI /v1/images/generations compatible
prompts.py       spec fields → layer-specific image prompts
postprocess.py   rembg wrapper, strips bg from character + foreground PNGs
config.yaml.example  API credentials template
```

### Decisions made

**No compositing in cellie.**
User clarified: cellie outputs cell resources only. A separate program (e.g. RHOUV_Show's
composite.py) does the actual frame assembly. Keeps concerns clean.

**Two image sizes, not one.**
Background and foreground generated at 1280×720 (landscape). Characters generated at
768×1024 (portrait). Reason: generating characters at 16:9 squashes full-body portraits.
Compositor scales/positions character sprites to fit its canvas.

**manifest.json alongside assets.**
Tells the consuming compositor which files exist and their layer roles without it needing
to know cellie's naming conventions. If foreground was not in spec, manifest has `null`
so compositor doesn't try to load a missing file.

**OpenAI images API shape.**
User has an AI API account that proxies multiple image models via a configurable URL.
Most aggregator services use OpenAI's `/v1/images/generations` shape. Implemented that;
handles both `b64_json` and `url` response formats since providers vary.

**character_size separate config key.**
Lets user tune portrait vs landscape per their API's supported sizes without touching code.

**rembg on character + foreground, not background.**
Background is an opaque scene plate — it must stay fully opaque. Characters and foreground
elements need transparency so the compositor can layer them. rembg runs only on those two.

**Layer prompt isolation.**
Problem: each layer generated independently — model puts bar counter in `back_wall` even
though `counter` is a separate layer. Two fixes added to `prompts.py`:
1. Depth zone label per layer band (0=full bg, 1–4=mid-ground, 5–9=near-ground, 10+=foreground)
   — scopes what depth the model should render.
2. Exclusion list — other layers' descriptions injected as "do not include (they are separate
   layers): …" — explicitly tells model what belongs in other layers.

---

## API switch + establish-then-decompose pipeline — Dec 2026

### Why we switched from OpenAI images API to Spiral

Initial config pointed at Spiral AI (`api.spiral.ai/v1`). Spiral's LLM proxy works with
OpenAI chat completions shape but does **not** expose `/v1/images/generations`. It has its
own image pipeline: `POST /v1/runs` with a tool catalog (`GET /v1/tools?category=image`),
async execution, and polling via `GET /v1/runs/{id}?wait_seconds=30`.

Rewrote `generator.py` to use Spiral's native API shape. `generator.py` now POSTs a run,
polls until complete, and downloads the result image from `output.items[0].url`.

### Why Seedream v5.5 over FLUX 3

FLUX 3 was first choice but its content safety filter rejected bar/alcohol scene content
even at `safety_tolerance: 4`. Switched to ByteDance Seedream v5.5 which:
- Has no explicit safety tolerance parameters (less restrictive in practice)
- Supports `background: transparent` natively — no rembg needed for overlay layers
- Uses named aspect ratio presets (`landscape_16_9`, `portrait_4_3`, etc.)
- Fixed pricing at $0.0527/image vs FLUX's per-megapixel

Seedream is used for the establishing shot and in `--no-reference` direct mode.

### Why establishing shot + reference-mode pipeline

**Problem observed:** layers generated independently with text-only exclusions produced
visually incoherent results. Sky was a straight-on window view; midground was an isometric
diorama; back_wall was a floating isolated unit. Same text descriptions, completely
different visual interpretations. The layers could not be composited into a believable scene.

**Root cause:** no shared visual ground truth. Text exclusions prevent content duplication
but do not enforce perspective, lighting angle, style rendering, or spatial scale.

**Solution — establish then decompose:**
1. Generate one **establishing shot** (Seedream v5.5) — a single coherent full-scene image
   that sets the visual ground truth: perspective, camera angle, lighting, style, scale.
2. Generate each layer by passing the establishing shot as `image_urls` to Qwen Image 3
   edit. Qwen sees the reference and extracts/isolates just that layer's element while
   matching the reference's visual language exactly.

Qwen Image 3 edit was chosen as the layer model because:
- Takes 1–3 reference images; order matters for style grounding
- Strong at isolating specific elements while maintaining style consistency
- $0.0975/image — predictable cost

Rembg still runs on overlay layers after Qwen generation (Qwen edit has no native
transparent output). Layer 0 background uses Qwen with a "remove foreground props" prompt
to produce a clean background plate in the same visual world.

**`--no-reference` flag** preserved for fast/cheap testing — skips establishing shot and
uses Seedream direct with text-only prompts. Layers won't be visually coherent but useful
for prompt iteration.

### Source of spec design

Layer stack concept derived from RHOUV_Show's composite.py render order:
  far chars → self-foreground crop → near silhouettes → arm overlays → drama clips
Generalised here to: background → characters (midground) → foreground.

---

## Prompt engineering learnings — Dec 2026

### depth_plan: spatial stage grammar

**Problem:** layers generated from text descriptions alone had inconsistent perspective,
lighting, and scale. Each layer interpreted the scene independently.

**Solution:** `depth_plan` field in the spec — a camera-POV description of the scene as
explicit depth planes ("camera at table height; counter at 6ft; back wall at 20ft").
Injected into the establishing shot and layer 0 prompts. When the model understands the
spatial stage it's building, extracted layers fit together correctly when composited.

The analogy: describe the set as a theater stage, not as a list of props.

### constraints: describe empty space, not compositor intent

**Mistake:** writing constraints as "6 character sprites will be composited here" caused
Qwen edit to generate 6 characters. The model reads instructions literally.

**Fix:** constraints must describe what must be *absent* ("this zone must be empty,
no obstructions") not what will be added downstream. The compositor's intent is irrelevant
to the image model — it only knows what to put in the image, not what others will add.

### bg plate: work with model priors, not against them

**Mistake:** trying to generate an empty dining salon (no table). Every image model's prior
for "superyacht dining salon" includes a table — no prompt text overrides that.

**Fix:** let the bg plate (layer 0) be the full scene naturally. The model generates what
it knows. The compositor slots characters between the full bg and the foreground occluder.
Only fight the model's prior when the scene type genuinely exists without that element.

### mode: direct vs reference — when to use each

| Layer type | Mode | Why |
|---|---|---|
| Background plate (layer 0) | direct | Full scene, no extraction needed |
| Mid-ground overlays (1–9) | reference | Must match establishing shot's visual world |
| Foreground occluders (10+) | direct | Camera-POV surface; reference confuses positioning |

Qwen edit is strong at style-consistent extraction but weak at spatial positioning of
surfaces. Direct mode + camera-POV language works better for foreground surfaces.

### animation cell framing: selective use

Adding "Animation production compositing layer:" to reference-mode overlay prompts
improved edge cleanliness on extracted elements. It tells the model *why* it needs clean
edges, not just that it does.

Do NOT add it to photorealistic direct-mode layers (layer 10+ surfaces) — it pushes the
model toward flat graphic output and loses photorealistic rendering.

### FLUX 3 Klein vs Seedream+Qwen

| Preset | Cost/scene | Quality | Notes |
|---|---|---|---|
| Seedream v5.5 + Qwen edit | ~$0.44 | Higher fidelity | Native transparency on overlays |
| FLUX 3 Klein + Klein edit | ~$0.036 | Comparable | No native transparency; schema uses `image_size` not `aspect_ratio` |

FLUX 3 Klein is 12× cheaper with comparable output for most scenes. Use Seedream preset
for hero/final assets; FLUX 3 Klein for iteration and testing.

**FLUX 3 Klein schema gotcha:** uses `image_size` (same presets as Seedream: `landscape_16_9`
etc.), not `aspect_ratio`/`resolution` like FLUX 3 full. No `safety_tolerance` field.
`generator.py` now detects model family via `_model_family()` and formats input correctly.

### _prompts.json

Every generation writes `_prompts.json` to the output directory alongside the PNGs.
Contains the full prompt text, model, and mode (reference/direct) for every layer.
Enables prompt↔output comparison across runs.
