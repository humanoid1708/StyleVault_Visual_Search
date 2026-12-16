"""OpenCLIP image + text embeddings (L2-normalised) in one shared vision-language space.

Image->image search compares image embeddings; text->image search embeds the query with the
text tower and compares it against the same image embeddings (that is what makes CLIP
"zero-shot": no fine-tuning on our catalog). Works with any open_clip model, e.g.
  ViT-B-32 / laion2b_s34b_b79k   (default)
  ViT-B-16-SigLIP / webli
  hf-hub:Marqo/marqo-fashionSigLIP
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import open_clip
import torch
from PIL import Image


class CLIPEmbedder:
    def __init__(
        self,
        model_name: str = "ViT-B-32",
        pretrained: Optional[str] = "laion2b_s34b_b79k",
        device: Optional[torch.device] = None,
    ):
        self.device = device or torch.device("cuda" if torch.cuda.is_available() else "cpu")
        kwargs = {} if model_name.startswith("hf-hub:") else {"pretrained": pretrained}
        self.model, _, self.preprocess = open_clip.create_model_and_transforms(
            model_name, device=self.device, **kwargs
        )
        self.tokenizer = open_clip.get_tokenizer(model_name)
        self.model.eval()
        self.model_name = model_name
        self.pretrained = pretrained
        # fp16 on GPU halves memory and roughly doubles throughput; outputs are cast back to fp32
        self.use_amp = self.device.type == "cuda"

    @property
    def dim(self) -> int:
        return int(self.embed_text(["a photo"]).shape[1])

    @torch.inference_mode()
    def _encode_images(self, batch: torch.Tensor) -> np.ndarray:
        with torch.autocast(self.device.type, enabled=self.use_amp):
            z = self.model.encode_image(batch.to(self.device, non_blocking=True))
        z = torch.nn.functional.normalize(z.float(), dim=-1)
        return z.cpu().numpy().astype(np.float32)

    def embed_pil(self, img: Image.Image) -> np.ndarray:
        return self._encode_images(self.preprocess(img.convert("RGB")).unsqueeze(0))[0]

    def embed_batch(self, images: list[Image.Image]) -> np.ndarray:
        if not images:
            return np.zeros((0, self.dim), dtype=np.float32)
        return self._encode_images(torch.stack([self.preprocess(im.convert("RGB")) for im in images]))

    def embed_tensors(self, batch: torch.Tensor) -> np.ndarray:
        """Already-preprocessed (B,3,H,W) tensors — used by the indexer's loader threads."""
        return self._encode_images(batch)

    @torch.inference_mode()
    def embed_text(self, texts: list[str]) -> np.ndarray:
        tokens = self.tokenizer(texts).to(self.device)
        with torch.autocast(self.device.type, enabled=self.use_amp):
            z = self.model.encode_text(tokens)
        z = torch.nn.functional.normalize(z.float(), dim=-1)
        return z.cpu().numpy().astype(np.float32)
