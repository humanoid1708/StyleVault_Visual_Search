Subset of 5,977 items (stratified), 1000 image queries, 400 text queries.

| Model | dim | img/s (encode, RTX 4050) | img->img P@10 type | img->img nDCG@10 | text->img P@10 type | text->img P@10 type+colour | text->img nDCG@10 |
|---|---|---|---|---|---|---|---|
| ViT-B-32/laion2b_s34b_b79k | 512 | 363.6 | 0.792 | 0.509 | 0.688 | 0.381 | 0.619 |
| ViT-B-16-SigLIP/webli | 768 | 144.5 | 0.798 | 0.501 | 0.721 | 0.391 | 0.637 |
| hf-hub:Marqo/marqo-fashionSigLIP | 768 | 142.2 | 0.798 | 0.525 | 0.695 | 0.397 | 0.639 |
