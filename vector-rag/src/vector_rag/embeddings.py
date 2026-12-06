import torch
from colpali_engine.models import ColQwen2, ColQwen2Processor
from PIL import Image
from huggingface_hub import snapshot_download

from .config import Settings


def _pick_device() -> str:
    if torch.backends.mps.is_available():
        return "mps"
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


class ColQwen2Embedder:
    def __init__(self, settings: Settings):
        self.device = _pick_device()
        # Resolve both repositories before loading. PEFT otherwise probes the Hub
        # even with cached weights when load_adapter receives a repository ID.
        base = snapshot_download(settings.colpali_base_model, revision=settings.colpali_base_revision,
                                 allow_patterns=["*.json", "*.safetensors"])
        adapter = snapshot_download(settings.colpali_model, revision=settings.colpali_revision,
                                    allow_patterns=["*.json", "*.safetensors", "*.txt", "*.jinja"])

        self.model = ColQwen2.from_pretrained(
            base,
            local_files_only=True,
            torch_dtype=torch.bfloat16,
            device_map=self.device,
        )
        self.model.load_adapter(adapter)
        self.model.eval()
        self.processor = ColQwen2Processor.from_pretrained(
            adapter, local_files_only=True,
        )

    @torch.no_grad()
    def embed_images(self, images: list[Image.Image]) -> list[list[list[float]]]:
        batch = self.processor.process_images(images).to(self.model.device)
        embeddings = self.model(**batch)
        return [e.float().cpu().tolist() for e in embeddings]

    @torch.no_grad()
    def embed_queries(self, queries: list[str]) -> list[list[list[float]]]:
        batch = self.processor.process_queries(queries).to(self.model.device)
        embeddings = self.model(**batch)
        return [e.float().cpu().tolist() for e in embeddings]
