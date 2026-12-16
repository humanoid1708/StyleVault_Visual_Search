Test set: 1000 queries over 44,441 items, k=10. Tuned weights (validation set): CLIP 0.3, colour 0.1, texture 0.0, type 0.6, hard filter=False.

| Method | P@10_type | P@10_type+colour | mAP@10 | nDCG@10 | Hit@1 |
|---|---|---|---|---|---|
| CLIP only | 0.849 | 0.361 | 0.809 | 0.550 | 0.897 |
| Colour only | 0.181 | 0.096 | 0.117 | 0.139 | 0.252 |
| Texture only | 0.236 | 0.056 | 0.151 | 0.126 | 0.290 |
| CLIP+colour+texture (old weights, no type) | 0.679 | 0.343 | 0.618 | 0.484 | 0.796 |
| Full hybrid, old weights, full scan | 0.848 | 0.410 | 0.831 | 0.579 | 0.873 |
| Full hybrid, old weights, FAISS pool=1000 (production) | 0.854 | 0.413 | 0.837 | 0.582 | 0.874 |
| Full hybrid, TUNED weights, pool=1000 | 0.891 | 0.428 | 0.892 | 0.604 | 0.892 |
