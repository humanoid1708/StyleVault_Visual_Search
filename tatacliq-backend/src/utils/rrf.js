/**
 * Reciprocal Rank Fusion (Cormack et al., 2009).
 *
 * Combines several ranked lists without needing their scores to be comparable — BM25-style
 * MongoDB text scores and CLIP cosine similarities live on different scales, so we fuse by
 * rank:  score(d) = sum_i  w_i / (k + rank_i(d)),  k = 60 (the paper's default).
 * Items found by both retrievers float to the top; items found by one still appear.
 */
export function reciprocalRankFusion(lists, { k = 60, weights } = {}) {
  const scores = new Map()
  lists.forEach((list, li) => {
    const w = weights?.[li] ?? 1
    list.forEach((id, rank) => {
      const key = String(id)
      scores.set(key, (scores.get(key) || 0) + w / (k + rank + 1))
    })
  })
  return [...scores.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([id, score]) => ({ id, score }))
}
