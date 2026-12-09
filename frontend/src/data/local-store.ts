import { SEED_ROWS } from './seed'
import type { EntryRow } from './types'

// 本地持久化。
// 历史版本把所有模块放进同一个 localStorage 键 pipeline-patrol:entries；
// 现在改为每个模块/切片一个分片键 pipeline-patrol:slice:<key>，
// 这样批量登记这类小切片写入时不会顺带序列化成千上万条无关记录（例如 8000 条清管归档）。
// 读取时仍兼容旧的整档键（合成本地试验档按整档注入）。

const LEGACY_STORAGE_KEY = 'pipeline-patrol:entries'
const SLICE_PREFIX = 'pipeline-patrol:slice:'

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function hasLocalStorage(): boolean {
  return typeof window !== 'undefined' && !!window.localStorage
}

function readLegacy(): Record<string, EntryRow[]> {
  const fallback = clone(SEED_ROWS)
  if (!hasLocalStorage()) {
    return fallback
  }
  const raw = window.localStorage.getItem(LEGACY_STORAGE_KEY)
  if (!raw) {
    return fallback
  }
  try {
    const parsed = JSON.parse(raw) as Record<string, EntryRow[]>
    // 旧整档优先于种子，但缺失的模块仍回落到种子。
    return { ...fallback, ...parsed }
  } catch {
    return fallback
  }
}

function readSliceFromStorage(key: string): EntryRow[] | null {
  if (!hasLocalStorage()) return null
  const raw = window.localStorage.getItem(SLICE_PREFIX + key)
  if (!raw) return null
  try {
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? (parsed as EntryRow[]) : null
  } catch {
    return null
  }
}

// 本会话内已读写的分片缓存；null 表示尚未初始化。
let sliceCache: Record<string, EntryRow[]> | null = null
// 旧整档解析结果缓存（整档在试验档流程中保持不变，分片写入走独立键）。
let legacyCache: Record<string, EntryRow[]> | null = null

function legacy(): Record<string, EntryRow[]> {
  if (legacyCache === null) {
    legacyCache = readLegacy()
  }
  return legacyCache
}

export function allRows(): Record<string, EntryRow[]> {
  const merged: Record<string, EntryRow[]> = { ...legacy() }
  if (hasLocalStorage()) {
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const storageKey = window.localStorage.key(i)
      if (storageKey && storageKey.startsWith(SLICE_PREFIX)) {
        const sliceKey = storageKey.slice(SLICE_PREFIX.length)
        const rows = readSliceFromStorage(sliceKey)
        if (rows) merged[sliceKey] = rows
      }
    }
  }
  if (sliceCache) {
    Object.assign(merged, sliceCache)
  }
  return merged
}

export function listRows(key: string): EntryRow[] {
  if (sliceCache && Object.prototype.hasOwnProperty.call(sliceCache, key)) {
    return sliceCache[key]
  }
  const sliced = readSliceFromStorage(key)
  if (sliced) {
    if (!sliceCache) sliceCache = {}
    sliceCache[key] = sliced
    return sliced
  }
  const fromLegacy = legacy()[key]
  if (Array.isArray(fromLegacy)) {
    if (!sliceCache) sliceCache = {}
    // 放进缓存但不立即回写分片；后续 saveRows 才落分片键。
    sliceCache[key] = fromLegacy
    return fromLegacy
  }
  const seeded = clone(SEED_ROWS[key] ?? [])
  if (!sliceCache) sliceCache = {}
  sliceCache[key] = seeded
  return seeded
}

export function saveRows(key: string, rows: EntryRow[]): void {
  if (!sliceCache) sliceCache = {}
  sliceCache[key] = rows
  if (hasLocalStorage()) {
    // 只写当前分片，避免写放大到无关的大模块。
    window.localStorage.setItem(SLICE_PREFIX + key, JSON.stringify(rows))
  }
}

export function resetRows(key: string): EntryRow[] {
  const rows = clone(SEED_ROWS[key] ?? [])
  saveRows(key, rows)
  return rows
}

export function storageKey(): string {
  return LEGACY_STORAGE_KEY
}

export function sliceStorageKey(key: string): string {
  return SLICE_PREFIX + key
}

/** 仅供单元测试重置模块级缓存。 */
export function resetStoreCacheForTest(): void {
  sliceCache = null
  legacyCache = null
}
