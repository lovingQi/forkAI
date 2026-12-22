import { onBeforeUnmount, onMounted, type Ref } from 'vue'

/**
 * 车载屏 HMI 全局内容区拖拽滚动兜底：
 * - 在 X11 鼠标模拟触摸屏、VNC 远程调试或桌面环境下，支持按住可滚动内容区直接上下/左右划动。
 * - 真实原生触摸事件（pointerType === 'touch'）交由浏览器原生 APZ/触控滚动处理，避免双重滚动冲突。
 * - 自动避让表单输入、滑块、画布、手控点动盘、按住说话以及已自行 preventDefault 的交互控件，
 *   并在判定为拖拽滚动后屏蔽松手时附带的 click，防止误触列表项或按钮。
 */

const DRAG_THRESHOLD_PX = 8
const INERTIA_MIN_VELOCITY = 0.25 // px/ms
const INERTIA_MAX_VELOCITY = 3.2 // px/ms
const INERTIA_DECAY_MS = 160
const INERTIA_STOP_SPEED = 0.04 // px/ms

const EXCLUDE_SELECTOR = [
  'input',
  'textarea',
  'select',
  'option',
  'canvas',
  '[contenteditable="true"]',
  '[data-no-drag-scroll]',
  '.forkai-drive-pad',
  '.el-slider'
].join(',')

interface ScrollCandidate {
  el: HTMLElement
  canY: boolean
  canX: boolean
}

function isScrollableOverflow(val: string): boolean {
  return val === 'auto' || val === 'scroll' || val === 'overlay'
}

function isOnScrollbar(el: HTMLElement, clientX: number, clientY: number): boolean {
  const rect = el.getBoundingClientRect()
  const vScrollbarWidth = el.offsetWidth - el.clientLeft - el.clientWidth
  if (vScrollbarWidth > 0 && clientX >= rect.left + el.clientLeft + el.clientWidth) {
    return true
  }
  const hScrollbarHeight = el.offsetHeight - el.clientTop - el.clientHeight
  if (hScrollbarHeight > 0 && clientY >= rect.top + el.clientTop + el.clientHeight) {
    return true
  }
  return false
}

function findScrollableAncestor(target: Element, root: HTMLElement): ScrollCandidate | null {
  let cur: Element | null = target
  while (cur && cur !== root.parentElement) {
    if (cur instanceof HTMLElement) {
      const style = window.getComputedStyle(cur)
      const canY = isScrollableOverflow(style.overflowY) && cur.scrollHeight > cur.clientHeight + 1
      const canX = isScrollableOverflow(style.overflowX) && cur.scrollWidth > cur.clientWidth + 1
      if (canY || canX) {
        return { el: cur, canY, canX }
      }
    }
    if (cur === root) break
    cur = cur.parentElement
  }
  return null
}

function clamp(val: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, val))
}

export function useTouchDragScroll(rootRef: Ref<HTMLElement | null>) {
  let activePointerId: number | null = null
  let activeTarget: ScrollCandidate | null = null
  let startX = 0
  let startY = 0
  let dragOriginX = 0
  let dragOriginY = 0
  let dragOriginScrollLeft = 0
  let dragOriginScrollTop = 0
  let dragging = false

  // 用于轻度惯性滑动的速度采样
  let lastMoveX = 0
  let lastMoveY = 0
  let lastMoveTs = 0
  let velocityX = 0
  let velocityY = 0
  let inertiaRaf = 0

  // 拖拽结束后短暂吞掉浏览器合成的 click 事件，防止误触
  let suppressClickTimer = 0
  let suppressClickActive = false

  function stopInertia() {
    if (inertiaRaf) {
      window.cancelAnimationFrame(inertiaRaf)
      inertiaRaf = 0
    }
  }

  function clearClickSuppression() {
    if (suppressClickTimer) {
      window.clearTimeout(suppressClickTimer)
      suppressClickTimer = 0
    }
    if (suppressClickActive) {
      window.removeEventListener('click', onCaptureClick, true)
      suppressClickActive = false
    }
  }

  function onCaptureClick(ev: MouseEvent) {
    ev.preventDefault()
    ev.stopPropagation()
    clearClickSuppression()
  }

  function armClickSuppression() {
    clearClickSuppression()
    suppressClickActive = true
    window.addEventListener('click', onCaptureClick, true)
    suppressClickTimer = window.setTimeout(clearClickSuppression, 80)
  }

  function onDragStart(ev: DragEvent) {
    if (activePointerId !== null) {
      ev.preventDefault()
    }
  }

  function detachWindowDragListeners() {
    window.removeEventListener('pointermove', onPointerMove, true)
    window.removeEventListener('pointerup', onPointerUp, true)
    window.removeEventListener('pointercancel', onPointerUp, true)
    window.removeEventListener('dragstart', onDragStart, true)
    rootRef.value?.classList.remove('is-drag-scrolling')
  }

  function startInertia(target: ScrollCandidate, vx: number, vy: number) {
    stopInertia()
    let curVx = target.canX ? clamp(vx, -INERTIA_MAX_VELOCITY, INERTIA_MAX_VELOCITY) : 0
    let curVy = target.canY ? clamp(vy, -INERTIA_MAX_VELOCITY, INERTIA_MAX_VELOCITY) : 0
    if (Math.hypot(curVx, curVy) < INERTIA_MIN_VELOCITY) return

    let prevTs = performance.now()
    const step = (now: number) => {
      const dt = Math.min(48, Math.max(1, now - prevTs))
      prevTs = now
      const decay = Math.exp(-dt / INERTIA_DECAY_MS)
      curVx *= decay
      curVy *= decay

      let moved = false
      if (target.canX && Math.abs(curVx) >= INERTIA_STOP_SPEED) {
        const before = target.el.scrollLeft
        target.el.scrollLeft = before - curVx * dt
        if (Math.abs(target.el.scrollLeft - before) > 0.1) moved = true
        else curVx = 0
      } else {
        curVx = 0
      }

      if (target.canY && Math.abs(curVy) >= INERTIA_STOP_SPEED) {
        const before = target.el.scrollTop
        target.el.scrollTop = before - curVy * dt
        if (Math.abs(target.el.scrollTop - before) > 0.1) moved = true
        else curVy = 0
      } else {
        curVy = 0
      }

      if (moved && (Math.abs(curVx) >= INERTIA_STOP_SPEED || Math.abs(curVy) >= INERTIA_STOP_SPEED)) {
        inertiaRaf = window.requestAnimationFrame(step)
      } else {
        inertiaRaf = 0
      }
    }
    inertiaRaf = window.requestAnimationFrame(step)
  }

  function onPointerDown(ev: PointerEvent) {
    stopInertia()

    if (ev.defaultPrevented) return
    if (!ev.isPrimary || ev.button !== 0) return
    // 原生触控交给浏览器自身的 touch/XInput2 滚动处理
    if (ev.pointerType === 'touch') return

    const root = rootRef.value
    const target = ev.target instanceof Element ? ev.target : null
    if (!root || !target) return
    if (target.closest(EXCLUDE_SELECTOR)) return

    const candidate = findScrollableAncestor(target, root)
    if (!candidate) return
    // 点在原生滚动条轨道/滑块上时不接管，保留原生滚动条拖动
    if (isOnScrollbar(candidate.el, ev.clientX, ev.clientY)) return

    activePointerId = ev.pointerId
    activeTarget = candidate
    startX = ev.clientX
    startY = ev.clientY
    lastMoveX = ev.clientX
    lastMoveY = ev.clientY
    lastMoveTs = performance.now()
    velocityX = 0
    velocityY = 0
    dragging = false

    window.addEventListener('pointermove', onPointerMove, true)
    window.addEventListener('pointerup', onPointerUp, true)
    window.addEventListener('pointercancel', onPointerUp, true)
    window.addEventListener('dragstart', onDragStart, true)
  }

  function onPointerMove(ev: PointerEvent) {
    if (ev.pointerId !== activePointerId || !activeTarget) return

    const dx = ev.clientX - startX
    const dy = ev.clientY - startY

    if (!dragging) {
      const triggered =
        (activeTarget.canY && Math.abs(dy) >= DRAG_THRESHOLD_PX) ||
        (activeTarget.canX && Math.abs(dx) >= DRAG_THRESHOLD_PX)
      if (!triggered) return

      dragging = true
      dragOriginX = ev.clientX
      dragOriginY = ev.clientY
      dragOriginScrollLeft = activeTarget.el.scrollLeft
      dragOriginScrollTop = activeTarget.el.scrollTop
      lastMoveX = ev.clientX
      lastMoveY = ev.clientY
      lastMoveTs = performance.now()
      rootRef.value?.classList.add('is-drag-scrolling')
    }

    if (activeTarget.canY) {
      activeTarget.el.scrollTop = dragOriginScrollTop - (ev.clientY - dragOriginY)
    }
    if (activeTarget.canX) {
      activeTarget.el.scrollLeft = dragOriginScrollLeft - (ev.clientX - dragOriginX)
    }

    const now = performance.now()
    const dt = now - lastMoveTs
    if (dt >= 4) {
      const instVx = (ev.clientX - lastMoveX) / dt
      const instVy = (ev.clientY - lastMoveY) / dt
      velocityX = velocityX * 0.4 + instVx * 0.6
      velocityY = velocityY * 0.4 + instVy * 0.6
      lastMoveX = ev.clientX
      lastMoveY = ev.clientY
      lastMoveTs = now
    }
  }

  function onPointerUp(ev: PointerEvent) {
    if (ev.pointerId !== activePointerId) return
    const target = activeTarget
    const wasDragging = dragging
    const isCancel = ev.type === 'pointercancel'
    const staleMs = performance.now() - lastMoveTs
    const finalVx = staleMs < 80 ? velocityX : 0
    const finalVy = staleMs < 80 ? velocityY : 0

    activePointerId = null
    activeTarget = null
    dragging = false
    detachWindowDragListeners()

    if (wasDragging) {
      armClickSuppression()
      if (!isCancel && target) {
        startInertia(target, finalVx, finalVy)
      }
    }
  }

  function onWheel() {
    stopInertia()
  }

  onMounted(() => {
    const root = rootRef.value
    if (!root) return
    root.addEventListener('pointerdown', onPointerDown)
    root.addEventListener('wheel', onWheel, { passive: true })
  })

  onBeforeUnmount(() => {
    stopInertia()
    clearClickSuppression()
    detachWindowDragListeners()
    const root = rootRef.value
    if (!root) return
    root.removeEventListener('pointerdown', onPointerDown)
    root.removeEventListener('wheel', onWheel)
  })
}
