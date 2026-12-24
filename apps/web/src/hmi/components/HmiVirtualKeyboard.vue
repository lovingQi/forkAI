<template>
  <section
    v-if="visible"
    ref="kbRef"
    class="hmi-vk"
    :class="{ compact: isPadMode }"
    data-testid="hmi-virtual-keyboard"
    :data-kb-mode="activeLayout"
    data-no-drag-scroll
    aria-label="车载屏虚拟键盘"
    @pointerdown.prevent
    @mousedown.prevent
  >
    <!-- 顶部输入回显 + 语音填字 + 收起 -->
    <div class="vk-bar">
      <div class="vk-preview">
        <span v-if="fieldLabel" class="vk-label">{{ fieldLabel }}</span>
        <span class="vk-val" :class="{ empty: !displayValue, mono: isMonoMode }" data-testid="hmi-vk-preview">
          {{ displayValue || fieldPlaceholder || '请输入内容' }}
        </span>
        <button
          v-if="isPassword"
          type="button"
          class="vk-mini-btn"
          data-testid="hmi-vk-toggle-pwd"
          :aria-label="showPassword ? '隐藏密码' : '显示密码'"
          @click="showPassword = !showPassword"
        >
          {{ showPassword ? '隐藏' : '明文' }}
        </button>
      </div>

      <div class="vk-bar-actions">
        <button
          v-if="!isPadMode && !isPassword"
          type="button"
          class="vk-dictate-btn"
          :class="{
            listening: dictation.status.value === 'listening',
            recognizing: dictation.status.value === 'recognizing'
          }"
          data-testid="hmi-vk-dictate"
          @click="onDictateClick"
        >
          <HmiIcon name="mic" :size="18" />
          <span>{{ dictateBtnLabel }}</span>
        </button>

        <button
          v-if="displayValue"
          type="button"
          class="vk-mini-btn"
          data-testid="hmi-vk-clear"
          @click="onClearAll"
        >
          清空
        </button>

        <button
          type="button"
          class="vk-done-top"
          data-testid="hmi-vk-close"
          @click="onDone"
        >
          收起
        </button>
      </div>
    </div>

    <!-- 中文拼音候选栏 / 语音听写状态条 -->
    <div
      v-if="!isPadMode && (langMode === 'zh' || dictationBanner)"
      class="vk-cand-bar"
      data-testid="hmi-vk-candidates"
    >
      <template v-if="dictationBanner">
        <span
          class="vk-dictate-msg"
          :class="{ live: dictation.status.value !== 'idle' }"
          data-testid="hmi-vk-dictate-status"
        >
          {{ dictationBanner }}
        </span>
        <button
          v-if="dictation.status.value === 'idle' && dictation.hint.value"
          type="button"
          class="vk-cand-nav"
          @click="dictation.clearHint()"
        >
          ✕
        </button>
      </template>

      <template v-else-if="pinyinRaw">
        <div class="vk-py-chip" data-testid="hmi-vk-pinyin">
          <span>{{ pinyinResult.display || pinyinRaw }}</span>
          <button
            type="button"
            class="vk-py-clear"
            aria-label="清除拼音"
            @click="resetPinyin"
          >
            ×
          </button>
        </div>

        <div class="vk-cand-list">
          <button
            v-for="(cand, idx) in pagedCandidates"
            :key="`${cand.text}-${idx}`"
            type="button"
            class="vk-cand-btn"
            :class="{ first: pageIndex === 0 && idx === 0 }"
            :data-testid="`hmi-vk-cand-${idx}`"
            @click="pickCandidate(cand)"
          >
            <span class="cand-idx">{{ idx + 1 }}</span>
            <span>{{ cand.text }}</span>
          </button>
          <span v-if="!pagedCandidates.length" class="vk-cand-empty">无匹配字词，点空格可输入字母</span>
        </div>

        <div v-if="totalPages > 1" class="vk-cand-pager">
          <button
            type="button"
            class="vk-cand-nav"
            :disabled="pageIndex <= 0"
            data-testid="hmi-vk-cand-prev"
            @click="pageIndex = Math.max(0, pageIndex - 1)"
          >
            ◀
          </button>
          <span class="vk-page-no">{{ pageIndex + 1 }}/{{ totalPages }}</span>
          <button
            type="button"
            class="vk-cand-nav"
            :disabled="pageIndex >= totalPages - 1"
            data-testid="hmi-vk-cand-next"
            @click="pageIndex = Math.min(totalPages - 1, pageIndex + 1)"
          >
            ▶
          </button>
        </div>
      </template>

      <template v-else>
        <span class="vk-cand-tip">
          离线拼音（支持全拼/简拼，如 chongdianzhuang、cdz、kuwei），或点右上角「语音填字」
        </span>
      </template>
    </div>

    <!-- 数字 / 小数 / IP 专用键盘 -->
    <div v-if="isPadMode" class="vk-num-grid" data-testid="hmi-vk-numpad">
      <button type="button" class="vk-key num" @click="onChar('1')">1</button>
      <button type="button" class="vk-key num" @click="onChar('2')">2</button>
      <button type="button" class="vk-key num" @click="onChar('3')">3</button>
      <button type="button" class="vk-key fn" data-testid="hmi-vk-backspace" @click="onBackspace">
        <HmiIcon name="backspace" :size="22" />
      </button>

      <button type="button" class="vk-key num" @click="onChar('4')">4</button>
      <button type="button" class="vk-key num" @click="onChar('5')">5</button>
      <button type="button" class="vk-key num" @click="onChar('6')">6</button>
      <button type="button" class="vk-key fn" @click="onClearAll">清空</button>

      <button type="button" class="vk-key num" @click="onChar('7')">7</button>
      <button type="button" class="vk-key num" @click="onChar('8')">8</button>
      <button type="button" class="vk-key num" @click="onChar('9')">9</button>
      <button type="button" class="vk-key primary span-row-2" data-testid="hmi-vk-done" @click="onDone">
        完成
      </button>

      <template v-if="baseMode === 'decimal'">
        <button type="button" class="vk-key fn" data-testid="hmi-vk-sign" @click="onToggleSign">±</button>
        <button type="button" class="vk-key num" @click="onChar('0')">0</button>
        <button type="button" class="vk-key num" data-testid="hmi-vk-dot" @click="onChar('.')">.</button>
      </template>
      <template v-else-if="baseMode === 'ip'">
        <button type="button" class="vk-key num span-col-2" @click="onChar('0')">0</button>
        <button type="button" class="vk-key num" data-testid="hmi-vk-dot" @click="onChar('.')">.</button>
      </template>
      <template v-else>
        <button type="button" class="vk-key num span-col-3" @click="onChar('0')">0</button>
      </template>
    </div>

    <!-- 符号与数字键盘页 -->
    <div v-else-if="symbolPage" class="vk-qwerty" data-testid="hmi-vk-symbols">
      <div class="vk-row">
        <button v-for="k in SYM_ROW1" :key="k" type="button" class="vk-key num" @click="onSymbol(k)">
          {{ k }}
        </button>
      </div>
      <div class="vk-row">
        <button v-for="k in SYM_ROW2" :key="k" type="button" class="vk-key" @click="onSymbol(k)">
          {{ k }}
        </button>
      </div>
      <div class="vk-row">
        <button v-for="k in SYM_ROW3" :key="k" type="button" class="vk-key" @click="onSymbol(k)">
          {{ k }}
        </button>
        <button type="button" class="vk-key fn wide-12" data-testid="hmi-vk-backspace" @click="onBackspace">
          <HmiIcon name="backspace" :size="20" />
        </button>
      </div>
      <div class="vk-row">
        <button type="button" class="vk-key fn wide-14" data-testid="hmi-vk-abc" @click="symbolPage = false">
          返回
        </button>
        <button type="button" class="vk-key" @click="onSymbol(',')">,</button>
        <button type="button" class="vk-key" @click="onSymbol('.')">.</button>
        <button type="button" class="vk-key space" @click="onSpace">空格</button>
        <button type="button" class="vk-key" @click="onSymbol('，')">，</button>
        <button type="button" class="vk-key" @click="onSymbol('。')">。</button>
        <button type="button" class="vk-key primary wide-15" data-testid="hmi-vk-done" @click="onDone">
          完成
        </button>
      </div>
    </div>

    <!-- QWERTY 中/英字母键盘页 -->
    <div v-else class="vk-qwerty" data-testid="hmi-vk-qwerty">
      <div class="vk-row">
        <button
          v-for="k in ROW1"
          :key="k"
          type="button"
          class="vk-key"
          :data-key="k"
          @click="onLetter(k)"
        >
          {{ displayLetter(k) }}
        </button>
      </div>

      <div class="vk-row indent">
        <button
          v-for="k in ROW2"
          :key="k"
          type="button"
          class="vk-key"
          :data-key="k"
          @click="onLetter(k)"
        >
          {{ displayLetter(k) }}
        </button>
      </div>

      <div class="vk-row">
        <button
          v-if="langMode === 'ascii'"
          type="button"
          class="vk-key fn wide-14"
          :class="{ active: shiftMode !== 'off' }"
          data-testid="hmi-vk-shift"
          @click="toggleShift"
        >
          {{ shiftMode === 'caps' ? '大写锁' : '⇧' }}
        </button>
        <button
          v-else
          type="button"
          class="vk-key fn wide-14"
          data-testid="hmi-vk-sym-shortcut"
          @click="openSymbols"
        >
          符号
        </button>

        <button
          v-for="k in ROW3"
          :key="k"
          type="button"
          class="vk-key"
          :data-key="k"
          @click="onLetter(k)"
        >
          {{ displayLetter(k) }}
        </button>

        <button type="button" class="vk-key fn wide-14" data-testid="hmi-vk-backspace" @click="onBackspace">
          <HmiIcon name="backspace" :size="20" />
        </button>
      </div>

      <div class="vk-row">
        <button type="button" class="vk-key fn wide-13" data-testid="hmi-vk-123" @click="openSymbols">
          123
        </button>
        <button
          v-if="!isPassword"
          type="button"
          class="vk-key fn wide-13"
          :class="{ active: langMode === 'zh' }"
          data-testid="hmi-vk-lang"
          @click="toggleLang"
        >
          {{ langMode === 'zh' ? '中 / 英' : '英 / 中' }}
        </button>
        <button type="button" class="vk-key" @click="onPunctuation(',')">
          {{ langMode === 'zh' ? '，' : ',' }}
        </button>
        <button type="button" class="vk-key space" data-testid="hmi-vk-space" @click="onSpace">
          {{ langMode === 'zh' && pinyinRaw ? '选首项' : '空格' }}
        </button>
        <button type="button" class="vk-key" @click="onPunctuation('.')">
          {{ langMode === 'zh' ? '。' : '.' }}
        </button>
        <button v-if="isTextarea" type="button" class="vk-key fn wide-11" @click="onEnter">
          换行
        </button>
        <button type="button" class="vk-key primary wide-15" data-testid="hmi-vk-done" @click="onDone">
          完成
        </button>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import HmiIcon from '@/hmi/components/HmiIcon.vue'
import { queryPinyin, type PinyinCandidate } from '@/hmi/keyboard/pinyinEngine'
import { useVoiceDictation } from '@/hmi/composables/useVoiceDictation'

type BaseMode = 'numeric' | 'decimal' | 'ip' | 'ascii' | 'zh'
type EditableEl = HTMLInputElement | HTMLTextAreaElement

const props = defineProps<{ suppressed?: boolean }>()

const route = useRoute()
const kbRef = ref<HTMLElement | null>(null)
const visible = ref(false)
const baseMode = ref<BaseMode>('zh')
const langMode = ref<'zh' | 'ascii'>('zh')
const symbolPage = ref(false)
const shiftMode = ref<'off' | 'once' | 'caps'>('off')
const showPassword = ref(false)
const fieldLabel = ref('')
const fieldPlaceholder = ref('')
const previewValue = ref('')
const isPassword = ref(false)
const isTextarea = ref(false)

// 拼音组词状态
const pinyinRaw = ref('')
const pageIndex = ref(0)
const PAGE_SIZE = 8

// HTML <input type="number"> 无法保留末尾小数点或单独负号，用镜像缓冲确保流畅输入
let activeEl: EditableEl | null = null
let isNumberType = false
let numBuffer = ''
let blurTimer = 0

const ROW1 = ['q', 'w', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p']
const ROW2 = ['a', 's', 'd', 'f', 'g', 'h', 'j', 'k', 'l']
const ROW3 = ['z', 'x', 'c', 'v', 'b', 'n', 'm']

const SYM_ROW1 = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0']
const SYM_ROW2 = ['-', '_', '/', ':', ';', '(', ')', '{', '}', '@']
const SYM_ROW3 = ['#', '$', '%', '&', '*', '+', '=', '!', '?']

const IGNORED_INPUT_TYPES = new Set([
  'checkbox',
  'radio',
  'range',
  'file',
  'button',
  'submit',
  'reset',
  'color',
  'hidden',
  'image',
  'date',
  'time',
  'datetime-local',
  'month',
  'week'
])

const isPadMode = computed(
  () => baseMode.value === 'numeric' || baseMode.value === 'decimal' || baseMode.value === 'ip'
)
const isMonoMode = computed(
  () => isPadMode.value || langMode.value === 'ascii' || isPassword.value
)
const activeLayout = computed(() => {
  if (isPadMode.value) return baseMode.value
  if (symbolPage.value) return 'symbols'
  return langMode.value
})

const displayValue = computed(() => {
  const val = previewValue.value
  if (!val) return ''
  if (isPassword.value && !showPassword.value) return '•'.repeat(Math.min(val.length, 24))
  return val
})

const pinyinResult = computed(() => queryPinyin(pinyinRaw.value))
const totalPages = computed(() =>
  Math.max(1, Math.ceil(pinyinResult.value.candidates.length / PAGE_SIZE))
)
const pagedCandidates = computed(() => {
  const start = pageIndex.value * PAGE_SIZE
  return pinyinResult.value.candidates.slice(start, start + PAGE_SIZE)
})

const dictation = useVoiceDictation((rawText) => {
  if (!activeEl) return
  let text = rawText.trim()
  // 单行输入框（如唤醒词、点位名、流程名）自动剥离语音识别句末标点
  if (!isTextarea.value && text.length > 1) {
    text = text.replace(/[。\.！!？?，,]+$/, '')
  }
  if (!text) return
  commitRawPinyinIfAny()
  insertIntoTarget(text)
  dispatchChange(activeEl)
})

const dictateBtnLabel = computed(() => {
  if (dictation.status.value === 'listening') return '点此结束'
  if (dictation.status.value === 'recognizing') return '识别中…'
  return '语音填字'
})

const dictationBanner = computed(() => {
  if (dictation.status.value === 'listening') return '正在听写，请靠近麦克风说话，说完再点「点此结束」…'
  if (dictation.status.value === 'recognizing') return '正在将语音转为文字…'
  return dictation.hint.value
})

function isEditableElement(node: EventTarget | null): node is EditableEl {
  if (!(node instanceof HTMLInputElement || node instanceof HTMLTextAreaElement)) return false
  if (node.disabled || node.readOnly) return false
  if (node.closest('[data-hmi-kb="none"]')) return false
  if (node instanceof HTMLInputElement) {
    const t = (node.type || 'text').toLowerCase()
    if (IGNORED_INPUT_TYPES.has(t)) return false
  }
  return true
}

function resolveMode(el: EditableEl): BaseMode {
  const explicit = (el.dataset.hmiKb || el.closest<HTMLElement>('[data-hmi-kb]')?.dataset.hmiKb || '').toLowerCase()
  if (explicit === 'numeric' || explicit === 'decimal' || explicit === 'ip' || explicit === 'ascii' || explicit === 'zh') {
    return explicit
  }
  const inputMode = (el.getAttribute('inputmode') || '').toLowerCase()
  if (el instanceof HTMLInputElement) {
    const t = (el.type || 'text').toLowerCase()
    if (t === 'password') {
      return inputMode === 'numeric' ? 'numeric' : 'ascii'
    }
    if (t === 'number') return 'decimal'
    if (t === 'email' || t === 'url') return 'ascii'
  }
  if (inputMode === 'decimal') return 'decimal'
  if (inputMode === 'numeric' || inputMode === 'tel') return 'numeric'
  return 'zh'
}

function resolveLabel(el: EditableEl): string {
  const aria = el.getAttribute('aria-label')
  if (aria) return aria.trim()
  if (el.id) {
    try {
      const label = document.querySelector(`label[for="${CSS.escape(el.id)}"]`)
      if (label?.textContent?.trim()) return label.textContent.trim()
    } catch {
      /* ignore invalid selector */
    }
  }
  const formItemLabel = el.closest('.el-form-item')?.querySelector('.el-form-item__label')
  if (formItemLabel?.textContent?.trim()) return formItemLabel.textContent.trim()
  const wrappedLabel = el.closest('label')
  if (wrappedLabel) {
    const clone = wrappedLabel.cloneNode(true) as HTMLElement
    clone.querySelectorAll('input, textarea, select, button').forEach((n) => n.remove())
    const text = clone.textContent?.trim()
    if (text && text.length <= 24) return text
  }
  return ''
}

function setNativeValue(el: EditableEl, next: string) {
  const proto =
    el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set
  if (setter) setter.call(el, next)
  else el.value = next
  el.dispatchEvent(new Event('input', { bubbles: true }))
}

function dispatchChange(el: EditableEl | null) {
  if (!el) return
  el.dispatchEvent(new Event('change', { bubbles: true }))
}

function syncKbHeightCss() {
  const h = visible.value && kbRef.value ? kbRef.value.offsetHeight : 0
  document.documentElement.style.setProperty('--hmi-kb-height', `${h}px`)
}

function scrollActiveIntoView() {
  const target = activeEl
  if (!target) return
  nextTick(() => {
    syncKbHeightCss()
    window.requestAnimationFrame(() => {
      syncKbHeightCss()
      if (activeEl === target && visible.value) {
        try {
          target.scrollIntoView({ block: 'nearest', inline: 'nearest' })
        } catch {
          /* ignore */
        }
      }
    })
  })
}

function openFor(el: EditableEl) {
  if (blurTimer) {
    window.clearTimeout(blurTimer)
    blurTimer = 0
  }
  const sameEl = activeEl === el && visible.value
  activeEl = el
  isTextarea.value = el instanceof HTMLTextAreaElement
  isPassword.value = el instanceof HTMLInputElement && el.type.toLowerCase() === 'password'
  isNumberType = el instanceof HTMLInputElement && el.type.toLowerCase() === 'number'
  const mode = resolveMode(el)
  baseMode.value = mode
  if (!sameEl) {
    langMode.value = mode === 'ascii' || isPassword.value ? 'ascii' : 'zh'
    symbolPage.value = false
    shiftMode.value = 'off'
    showPassword.value = false
    resetPinyin()
    dictation.clearHint()
  }
  fieldLabel.value = resolveLabel(el)
  fieldPlaceholder.value = el.placeholder || ''
  previewValue.value = el.value
  numBuffer = el.value
  visible.value = true
  scrollActiveIntoView()
}

function closeKeyboard(blurTarget: boolean) {
  if (blurTimer) {
    window.clearTimeout(blurTimer)
    blurTimer = 0
  }
  if (dictation.status.value !== 'idle') {
    dictation.cancel()
  }
  dictation.clearHint()
  const target = activeEl
  if (pinyinRaw.value && target) {
    commitRawPinyinIfAny()
  }
  resetPinyin()
  visible.value = false
  activeEl = null
  document.documentElement.style.setProperty('--hmi-kb-height', '0px')
  if (target) {
    dispatchChange(target)
    if (blurTarget && document.activeElement === target) {
      target.blur()
    }
  }
}

function resetPinyin() {
  pinyinRaw.value = ''
  pageIndex.value = 0
}

function commitRawPinyinIfAny() {
  if (!pinyinRaw.value) return
  const raw = pinyinRaw.value
  resetPinyin()
  insertIntoTarget(raw)
}

function insertIntoTarget(text: string) {
  const el = activeEl
  if (!el || !text) return

  if (isNumberType) {
    for (const ch of text) {
      if (ch >= '0' && ch <= '9') {
        numBuffer += ch
        setNativeValue(el, numBuffer)
        previewValue.value = numBuffer
      } else if (ch === '.' && !numBuffer.includes('.')) {
        numBuffer = numBuffer === '' || numBuffer === '-' ? `${numBuffer}0.` : `${numBuffer}.`
        previewValue.value = numBuffer
      } else if (ch === '-' && numBuffer === '') {
        numBuffer = '-'
        previewValue.value = numBuffer
      }
    }
    return
  }

  let start = el.value.length
  let end = el.value.length
  try {
    if (typeof el.selectionStart === 'number' && typeof el.selectionEnd === 'number') {
      start = el.selectionStart
      end = el.selectionEnd
    }
  } catch {
    /* ignore */
  }

  let next = el.value.slice(0, start) + text + el.value.slice(end)
  let caret = start + text.length
  if (el.maxLength > 0 && next.length > el.maxLength) {
    const allowed = Math.max(0, el.maxLength - (el.value.length - (end - start)))
    const clipped = text.slice(0, allowed)
    next = el.value.slice(0, start) + clipped + el.value.slice(end)
    caret = start + clipped.length
  }

  setNativeValue(el, next)
  previewValue.value = el.value
  try {
    el.setSelectionRange(caret, caret)
  } catch {
    /* ignore */
  }
}

function onChar(ch: string) {
  if (!activeEl) return
  if (baseMode.value === 'ip' && ch === '.') {
    // 防止连续两个点
    if (activeEl.value.endsWith('.')) return
  }
  insertIntoTarget(ch)
}

function onToggleSign() {
  const el = activeEl
  if (!el) return
  if (isNumberType) {
    if (numBuffer.startsWith('-')) {
      numBuffer = numBuffer.slice(1)
    } else {
      numBuffer = `-${numBuffer}`
    }
    previewValue.value = numBuffer
    if (numBuffer !== '-' && !numBuffer.endsWith('.')) {
      setNativeValue(el, numBuffer)
    } else if (numBuffer === '') {
      setNativeValue(el, '')
    }
    return
  }
  const cur = el.value
  const next = cur.startsWith('-') ? cur.slice(1) : `-${cur}`
  setNativeValue(el, next)
  previewValue.value = el.value
  try {
    el.setSelectionRange(next.length, next.length)
  } catch {
    /* ignore */
  }
}

function displayLetter(k: string): string {
  if (langMode.value === 'ascii' && shiftMode.value !== 'off') return k.toUpperCase()
  return k
}

function onLetter(k: string) {
  if (!activeEl) return
  dictation.clearHint()
  if (langMode.value === 'zh') {
    if (pinyinRaw.value.length >= 24) return
    pinyinRaw.value += k
    pageIndex.value = 0
    return
  }
  const ch = shiftMode.value !== 'off' ? k.toUpperCase() : k
  insertIntoTarget(ch)
  if (shiftMode.value === 'once') shiftMode.value = 'off'
}

function pickCandidate(cand: PinyinCandidate) {
  if (!activeEl) return
  insertIntoTarget(cand.text)
  const rest = pinyinRaw.value.slice(Math.max(1, cand.consume))
  pinyinRaw.value = rest
  pageIndex.value = 0
}

function onSymbol(sym: string) {
  if (!activeEl) return
  commitRawPinyinIfAny()
  insertIntoTarget(sym)
}

function onPunctuation(asciiChar: ',' | '.') {
  if (!activeEl) return
  if (langMode.value === 'zh' && pinyinRaw.value) {
    const first = pinyinResult.value.candidates[0]
    if (first) pickCandidate(first)
    else commitRawPinyinIfAny()
  }
  const ch = langMode.value === 'zh' ? (asciiChar === ',' ? '，' : '。') : asciiChar
  insertIntoTarget(ch)
}

function onSpace() {
  if (!activeEl) return
  if (langMode.value === 'zh' && pinyinRaw.value) {
    const first = pinyinResult.value.candidates[0]
    if (first) {
      pickCandidate(first)
      return
    }
    commitRawPinyinIfAny()
    return
  }
  insertIntoTarget(' ')
}

function onEnter() {
  if (!activeEl) return
  commitRawPinyinIfAny()
  if (isTextarea.value) {
    insertIntoTarget('\n')
  } else {
    onDone()
  }
}

function onBackspace() {
  const el = activeEl
  if (!el) return
  if (langMode.value === 'zh' && pinyinRaw.value) {
    pinyinRaw.value = pinyinRaw.value.slice(0, -1)
    pageIndex.value = 0
    return
  }
  if (isNumberType) {
    if (!numBuffer) return
    numBuffer = numBuffer.slice(0, -1)
    previewValue.value = numBuffer
    if (numBuffer === '' || numBuffer === '-') {
      setNativeValue(el, '')
    } else if (numBuffer.endsWith('.')) {
      setNativeValue(el, numBuffer.slice(0, -1))
    } else {
      setNativeValue(el, numBuffer)
    }
    return
  }

  let start = el.value.length
  let end = el.value.length
  try {
    if (typeof el.selectionStart === 'number' && typeof el.selectionEnd === 'number') {
      start = el.selectionStart
      end = el.selectionEnd
    }
  } catch {
    /* ignore */
  }
  if (start === 0 && end === 0) return
  const delStart = start === end ? Math.max(0, start - 1) : start
  const next = el.value.slice(0, delStart) + el.value.slice(end)
  setNativeValue(el, next)
  previewValue.value = el.value
  try {
    el.setSelectionRange(delStart, delStart)
  } catch {
    /* ignore */
  }
}

function onClearAll() {
  const el = activeEl
  if (!el) return
  resetPinyin()
  numBuffer = ''
  setNativeValue(el, '')
  previewValue.value = ''
}

function toggleShift() {
  if (shiftMode.value === 'off') shiftMode.value = 'once'
  else if (shiftMode.value === 'once') shiftMode.value = 'caps'
  else shiftMode.value = 'off'
}

function toggleLang() {
  if (pinyinRaw.value) commitRawPinyinIfAny()
  langMode.value = langMode.value === 'zh' ? 'ascii' : 'zh'
  symbolPage.value = false
  shiftMode.value = 'off'
}

function openSymbols() {
  if (pinyinRaw.value) commitRawPinyinIfAny()
  symbolPage.value = true
}

function onDictateClick() {
  if (pinyinRaw.value) commitRawPinyinIfAny()
  dictation.toggle()
}

function onDone() {
  closeKeyboard(true)
}

function onFocusIn(ev: FocusEvent) {
  if (props.suppressed) return
  const target = ev.target
  if (!isEditableElement(target)) return
  openFor(target)
}

function onFocusOut() {
  if (!visible.value) return
  if (blurTimer) window.clearTimeout(blurTimer)
  blurTimer = window.setTimeout(() => {
    blurTimer = 0
    const cur = document.activeElement
    if (cur && isEditableElement(cur)) {
      if (cur !== activeEl) openFor(cur)
      return
    }
    closeKeyboard(false)
  }, 80)
}

function onExternalInput(ev: Event) {
  if (!visible.value || !activeEl || ev.target !== activeEl) return
  previewValue.value = activeEl.value
  if (isNumberType) numBuffer = activeEl.value
}

function onKeyDown(ev: KeyboardEvent) {
  if (!visible.value) return
  if (ev.key === 'Escape') {
    closeKeyboard(true)
  }
}

watch(
  () => props.suppressed,
  (sup) => {
    if (sup && visible.value) closeKeyboard(true)
  }
)

watch(
  () => route.fullPath,
  () => {
    if (visible.value) closeKeyboard(false)
  }
)

watch([visible, activeLayout], () => {
  nextTick(syncKbHeightCss)
})

onMounted(() => {
  document.addEventListener('focusin', onFocusIn, true)
  document.addEventListener('focusout', onFocusOut, true)
  document.addEventListener('input', onExternalInput, true)
  window.addEventListener('keydown', onKeyDown)
})

onBeforeUnmount(() => {
  document.removeEventListener('focusin', onFocusIn, true)
  document.removeEventListener('focusout', onFocusOut, true)
  document.removeEventListener('input', onExternalInput, true)
  window.removeEventListener('keydown', onKeyDown)
  closeKeyboard(false)
})
</script>

<style scoped>
.hmi-vk {
  position: relative;
  z-index: 2600;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 14px 10px;
  background: var(--hmi-surface-1);
  border-top: 2px solid var(--hmi-line-strong);
  box-shadow: 0 -10px 28px rgba(0, 0, 0, 0.22);
  user-select: none;
  touch-action: manipulation;
}

.vk-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 42px;
}

.vk-preview {
  flex: 1;
  min-width: 0;
  min-height: 40px;
  padding: 0 12px;
  border-radius: 10px;
  background: var(--hmi-surface-inset);
  border: 1px solid var(--hmi-line);
  display: flex;
  align-items: center;
  gap: 10px;
}

.vk-label {
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
  font-size: 13px;
  font-weight: 700;
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.vk-val {
  flex: 1;
  min-width: 0;
  font-size: 18px;
  font-weight: 700;
  color: var(--hmi-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.vk-val.empty {
  font-weight: 500;
  font-size: 15px;
  color: var(--hmi-muted);
}

.vk-val.mono {
  font-family: 'JetBrains Mono', 'Fira Code', monospace;
}

.vk-bar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.vk-mini-btn,
.vk-done-top,
.vk-dictate-btn {
  min-height: 40px;
  padding: 0 14px;
  border-radius: 10px;
  border: 1px solid var(--hmi-line-strong);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 15px;
  font-weight: 700;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
}

.vk-done-top {
  background: var(--hmi-surface-inset);
  color: var(--hmi-text-2);
}

.vk-dictate-btn {
  background: var(--hmi-accent-soft);
  border-color: var(--hmi-accent-border);
  color: var(--hmi-accent);
}

.vk-dictate-btn.listening {
  background: var(--hmi-danger);
  border-color: var(--hmi-danger);
  color: #ffffff;
  box-shadow: 0 0 0 4px var(--hmi-danger-soft);
}

.vk-dictate-btn.recognizing {
  background: var(--hmi-warn-soft);
  border-color: var(--hmi-warn);
  color: var(--hmi-warn);
}

.vk-cand-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 42px;
  padding: 4px 10px;
  border-radius: 10px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
}

.vk-py-chip {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 8px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
  font-size: 16px;
  font-weight: 800;
  font-family: 'JetBrains Mono', monospace;
}

.vk-py-clear {
  width: 22px;
  height: 22px;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: inherit;
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
  display: grid;
  place-items: center;
}

.vk-cand-list {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 6px;
  overflow: hidden;
}

.vk-cand-btn {
  min-height: 36px;
  padding: 0 12px;
  border-radius: 8px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-1);
  color: var(--hmi-text);
  font-size: 18px;
  font-weight: 700;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  white-space: nowrap;
}

.vk-cand-btn.first {
  background: var(--hmi-accent);
  border-color: var(--hmi-accent);
  color: var(--hmi-accent-text);
}

.vk-cand-btn .cand-idx {
  font-size: 12px;
  opacity: 0.7;
}

.vk-cand-pager {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.vk-cand-nav {
  min-width: 38px;
  height: 36px;
  border-radius: 8px;
  border: 1px solid var(--hmi-line-strong);
  background: var(--hmi-surface-1);
  color: var(--hmi-text);
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
}

.vk-cand-nav:disabled {
  opacity: 0.35;
  cursor: default;
}

.vk-page-no {
  font-size: 13px;
  color: var(--hmi-muted);
  min-width: 34px;
  text-align: center;
}

.vk-cand-tip,
.vk-cand-empty,
.vk-dictate-msg {
  flex: 1;
  font-size: 14px;
  color: var(--hmi-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.vk-dictate-msg.live {
  color: var(--hmi-accent);
  font-weight: 700;
}

/* 数字/IP 键盘网格 */
.vk-num-grid {
  width: min(640px, 100%);
  margin: 0 auto;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  grid-auto-rows: 50px;
  gap: 6px;
}

.span-row-2 {
  grid-row: span 2;
}

.span-col-2 {
  grid-column: span 2;
}

.span-col-3 {
  grid-column: span 3;
}

/* QWERTY 键盘网格 */
.vk-qwerty {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.vk-row {
  display: flex;
  gap: 6px;
}

.vk-row.indent {
  padding: 0 3.5%;
}

.vk-key {
  flex: 1;
  min-width: 0;
  min-height: 46px;
  padding: 0 6px;
  border-radius: 10px;
  border: 1px solid var(--hmi-line-strong);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 20px;
  font-weight: 700;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 2px 0 rgba(15, 29, 54, 0.14), var(--hmi-chamfer);
  transition: transform 60ms ease, background-color 80ms ease;
}

.vk-key:active {
  transform: scale(0.96);
  background: var(--hmi-surface-hover);
}

.vk-key.num {
  font-size: 22px;
  font-weight: 800;
  font-family: 'JetBrains Mono', 'Fira Code', monospace;
}

.vk-key.fn {
  background: var(--hmi-surface-inset);
  color: var(--hmi-text-2);
  font-size: 16px;
}

.vk-key.fn.active {
  background: var(--hmi-accent-soft);
  border-color: var(--hmi-accent-border);
  color: var(--hmi-accent);
}

.vk-key.primary {
  background: linear-gradient(135deg, var(--hmi-accent) 0%, var(--hmi-accent-2) 100%);
  border-color: var(--hmi-accent);
  color: var(--hmi-accent-text);
  font-size: 18px;
}

.vk-key.wide-11 { flex: 1.1; }
.vk-key.wide-12 { flex: 1.2; }
.vk-key.wide-13 { flex: 1.3; }
.vk-key.wide-14 { flex: 1.45; }
.vk-key.wide-15 { flex: 1.6; }
.vk-key.space {
  flex: 3.4;
  font-size: 16px;
  color: var(--hmi-text-2);
}
</style>
