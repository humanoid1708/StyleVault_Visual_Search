import { test } from 'node:test'
import assert from 'node:assert/strict'
import { reciprocalRankFusion } from '../src/utils/rrf.js'

test('items found by both retrievers rank first', () => {
  const fused = reciprocalRankFusion([['a', 'b', 'c'], ['c', 'd', 'a']]).map(x => x.id)
  assert.deepEqual(fused.slice(0, 2).sort(), ['a', 'c'])
  assert.equal(fused.length, 4)
})

test('scores follow 1/(k+rank)', () => {
  const [top] = reciprocalRankFusion([['x']], { k: 60 })
  assert.equal(top.score, 1 / 61)
})

test('empty lists are fine (ML service down => keyword only)', () => {
  assert.deepEqual(reciprocalRankFusion([['a'], []]).map(x => x.id), ['a'])
})
