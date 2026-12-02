import requests
from pathlib import Path

_SIZE_TO_SEEDREAM = {
    "1280x720":  "landscape_16_9",
    "1920x1080": "landscape_16_9",
    "1024x576":  "landscape_16_9",
    "768x1024":  "portrait_4_3",
    "1024x768":  "landscape_4_3",
    "1024x1024": "square_hd",
}

_SIZE_TO_FLUX_ASPECT = {
    "1280x720":  "16:9",
    "1920x1080": "16:9",
    "1024x576":  "16:9",
    "768x1024":  "3:4",
    "1024x768":  "4:3",
    "1024x1024": "1:1",
}


def _model_family(model: str) -> str:
    m = model.lower()
    if "seedream" in m or "bytedance" in m:
        return "seedream"       # image_size + background
    if "flux-3/klein" in m:
        return "flux-klein"     # image_size, no background, no safety_tolerance
    if "flux" in m or "blackforestlabs" in m:
        return "flux"           # aspect_ratio + resolution + safety_tolerance
    if "qwen" in m or "alibaba" in m:
        return "qwen"           # image_urls edit model
    return "generic"


class ImageGenerator:
    def __init__(
        self,
        api_url: str,
        api_key: str,
        model: str,
        size: str = "1280x720",
        provider: str = "fal",
        layer_model: str = "alibaba/qwen-image-3/edit",
    ):
        self.api_url = api_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.layer_model = layer_model
        self.provider = provider
        self.size = size
        self.seedream_size = _SIZE_TO_SEEDREAM.get(size, "landscape_16_9")
        self.flux_aspect = _SIZE_TO_FLUX_ASPECT.get(size, "16:9")
        self.last_url: str | None = None

    def generate(
        self,
        prompt: str,
        output_path: Path,
        transparent: bool = False,
        reference_url: str | None = None,
    ) -> Path:
        if reference_url:
            return self._generate_with_reference(prompt, output_path, reference_url)
        return self._generate_new(prompt, output_path, transparent)

    def _generate_new(self, prompt: str, output_path: Path, transparent: bool) -> Path:
        family = _model_family(self.model)
        if family == "seedream":
            payload = {
                "prompt": prompt,
                "image_size": self.seedream_size,
                "output_format": "png",
                "background": "transparent" if transparent else "opaque",
            }
        elif family == "flux-klein":
            payload = {
                "prompt": prompt,
                "image_size": self.seedream_size,  # same preset names as Seedream
                "output_format": "png",
                "enable_prompt_expansion": False,
            }
        elif family == "flux":
            payload = {
                "prompt": prompt,
                "aspect_ratio": self.flux_aspect,
                "output_format": "png",
                "resolution": "1k",
                "safety_tolerance": 4,
            }
        else:
            payload = {"prompt": prompt, "output_format": "png"}

        return self._run(self.model, payload, output_path)

    def _generate_with_reference(self, prompt: str, output_path: Path, reference_url: str) -> Path:
        family = _model_family(self.layer_model)
        if family == "flux-klein":
            payload = {
                "prompt": prompt,
                "image_urls": [reference_url],
                "image_size": self.seedream_size,
                "output_format": "png",
                "enable_prompt_expansion": False,
            }
        elif family == "flux":
            payload = {
                "prompt": prompt,
                "image_urls": [reference_url],
                "aspect_ratio": self.flux_aspect,
                "output_format": "png",
                "safety_tolerance": 4,
            }
        else:
            # Qwen edit
            payload = {
                "prompt": prompt,
                "image_urls": [reference_url],
                "output_format": "png",
                "enable_prompt_expansion": False,
            }

        return self._run(self.layer_model, payload, output_path)

    def _run(self, model: str, input_payload: dict, output_path: Path) -> Path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        resp = requests.post(
            f"{self.api_url}/runs",
            headers=headers,
            json={"provider": self.provider, "model": model, "input": input_payload},
            timeout=30,
        )
        resp.raise_for_status()
        run = resp.json()
        run_id = run["id"]

        while run["status"] not in ("completed", "failed", "canceled"):
            resp = requests.get(
                f"{self.api_url}/runs/{run_id}?wait_seconds=30",
                headers=headers,
                timeout=60,
            )
            resp.raise_for_status()
            run = resp.json()

        if run["status"] != "completed":
            err = run.get("error") or {}
            raise RuntimeError(f"Run {run_id} {run['status']}: {err.get('message', 'unknown error')}")

        image_url = run["output"]["items"][0]["url"]
        self.last_url = image_url

        img = requests.get(image_url, timeout=60)
        img.raise_for_status()
        output_path.write_bytes(img.content)
        return output_path
