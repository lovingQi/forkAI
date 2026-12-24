/**
 * 离线轻量拼音输入引擎：
 * - 支持单音节全拼（ni -> 你…）、多音节连拼切分（nihao -> 你好 / 你…）、
 *   词组前缀匹配（chongd -> 充电 / 充电桩）与声母简拼（cdz -> 充电桩、djd -> 待机点）。
 * - 零网络依赖、纯内存查表，单次查询 < 1ms。
 */
import { PINYIN_CHARS, PINYIN_PHRASES } from './pinyinData'

export interface PinyinCandidate {
  text: string
  /** 选中该候选词后应消费掉的拼音前缀长度 */
  consume: number
}

export interface PinyinQueryResult {
  /** 切分后的可读拼音展示，例如 "chong'dian'zhuang" */
  display: string
  candidates: PinyinCandidate[]
}

const ALL_SYLLABLES = Object.keys(PINYIN_CHARS)
const SYLLABLE_SET = new Set(ALL_SYLLABLES)
const MAX_SYL_LEN = 6

/** 贪心正向最大匹配，将连续拼音切分为音节序列（如 "quzhanban" -> ["qu", "zhan", "ban"]）。 */
export function segmentPinyin(raw: string): string[] {
  const input = raw.toLowerCase().replace(/[^a-z]/g, '')
  if (!input) return []
  const out: string[] = []
  let i = 0
  while (i < input.length) {
    let matched = ''
    const maxLen = Math.min(MAX_SYL_LEN, input.length - i)
    for (let len = maxLen; len >= 1; len--) {
      const sub = input.slice(i, i + len)
      if (SYLLABLE_SET.has(sub)) {
        // 避免如 "xian" 被贪心切掉导致尾部残留无法成音节的单字母，若剩余首字母无法匹配任何音节前缀则回退一格
        const rest = input.slice(i + len)
        if (rest.length > 0 && len > 1 && !hasSyllablePrefix(rest)) {
          continue
        }
        matched = sub
        break
      }
    }
    if (matched) {
      out.push(matched)
      i += matched.length
    } else {
      out.push(input.slice(i))
      break
    }
  }
  return out
}

function hasSyllablePrefix(s: string): boolean {
  const head = s.slice(0, 2)
  for (let i = 0; i < ALL_SYLLABLES.length; i++) {
    const syl = ALL_SYLLABLES[i]
    if (syl.startsWith(s[0]) && (s.length === 1 || syl.startsWith(head) || SYLLABLE_SET.has(s[0]))) {
      return true
    }
  }
  return false
}

/** 根据当前输入的拼音字母返回候选字词列表（按优先级去重）。 */
export function queryPinyin(raw: string): PinyinQueryResult {
  const input = raw.toLowerCase().replace(/[^a-z]/g, '')
  if (!input) return { display: '', candidates: [] }

  const segs = segmentPinyin(input)
  const display = segs.join("'")
  const candidates: PinyinCandidate[] = []
  const seen = new Set<string>()

  const push = (text: string, consume: number) => {
    if (!text || seen.has(text)) return
    seen.add(text)
    candidates.push({ text, consume })
  }

  // 1. 完整词组精确匹配（最高优先）
  for (const [full, , word] of PINYIN_PHRASES) {
    if (full === input) push(word, input.length)
  }

  // 2. 简拼精确匹配（如 cdz -> 充电桩、nh -> 你好）
  if (input.length >= 2) {
    for (const [, initials, word] of PINYIN_PHRASES) {
      if (initials === input) push(word, input.length)
    }
  }

  // 3. 词组前缀匹配（如 chongd -> 充电 / 充电桩）
  if (input.length >= 2) {
    let prefixHits = 0
    for (const [full, , word] of PINYIN_PHRASES) {
      if (full !== input && full.startsWith(input)) {
        push(word, input.length)
        if (++prefixHits >= 12) break
      }
    }
  }

  // 4. 单音节精确匹配（全部候选字）
  const exactChars = PINYIN_CHARS[input]
  if (exactChars) {
    for (const ch of exactChars) {
      push(ch, input.length)
    }
  }

  // 5. 多音节连拼：优先匹配前 2 音节组成的词组，再给首音节候选字（选中后保留后续拼音继续选）
  if (segs.length >= 2) {
    const firstTwo = segs[0] + segs[1]
    if (firstTwo.length < input.length) {
      for (const [full, , word] of PINYIN_PHRASES) {
        if (full === firstTwo) push(word, firstTwo.length)
      }
    }
    const firstChars = PINYIN_CHARS[segs[0]]
    if (firstChars) {
      for (const ch of firstChars) {
        push(ch, segs[0].length)
      }
    }
  }

  // 6. 简拼前缀匹配（如 cd -> 充电 / 充电桩）
  if (input.length >= 2) {
    let initPrefixHits = 0
    for (const [, initials, word] of PINYIN_PHRASES) {
      if (initials !== input && initials.startsWith(input)) {
        push(word, input.length)
        if (++initPrefixHits >= 8) break
      }
    }
  }

  // 7. 单音节前缀补全（如只打了 "zh" / "ch" / "q"，给以该前缀开头的高频单字）
  if (!exactChars && segs.length === 1) {
    const matchedSyls = ALL_SYLLABLES.filter((s) => s.startsWith(input))
    // 轮询取每个前缀音节的前几个高频字，避免被第一个音节占满
    for (let rank = 0; rank < 4 && candidates.length < 48; rank++) {
      for (const syl of matchedSyls) {
        const chars = PINYIN_CHARS[syl]
        if (chars && rank < chars.length) {
          push(chars[rank], input.length)
          if (candidates.length >= 48) break
        }
      }
    }
  }

  return { display, candidates }
}
