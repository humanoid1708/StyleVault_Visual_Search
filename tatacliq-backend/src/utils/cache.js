import { LRUCache } from 'lru-cache'

/**
 * In-process LRU caches for ML responses. "Similar items" for a product never change between
 * index rebuilds, so caching them removes repeated ML calls on popular product pages.
 * (Single-instance only — with several backend replicas this would move to Redis.)
 */
export const similarCache = new LRUCache({ max: 5000, ttl: 1000 * 60 * 60 })
export const textSearchCache = new LRUCache({ max: 2000, ttl: 1000 * 60 * 10 })
