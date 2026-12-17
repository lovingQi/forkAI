<template>
  <div class="hero-wrap" :class="`tone-${tone}`">
    <svg class="platform-halo" viewBox="0 0 360 110" aria-hidden="true">
      <defs>
        <radialGradient :id="haloId" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stop-color="currentColor" stop-opacity="0.24" />
          <stop offset="68%" stop-color="currentColor" stop-opacity="0.06" />
          <stop offset="100%" stop-color="currentColor" stop-opacity="0" />
        </radialGradient>
      </defs>
      <ellipse cx="180" cy="60" rx="164" ry="42" :fill="`url(#${haloId})`" />
      <ellipse cx="180" cy="60" rx="146" ry="34" fill="none" stroke="currentColor" stroke-opacity="0.28" stroke-width="1.4" />
      <ellipse cx="180" cy="60" rx="112" ry="23" fill="none" stroke="currentColor" stroke-opacity="0.16" stroke-width="1" stroke-dasharray="5 6" />
    </svg>

    <!-- 3/4 立体叉车与传感器方位联动光效层（底层地面区 + 车体 + 顶层雷达与标注） -->
    <div class="vehicle-box">
      <!-- Layer 1：车底地面避障区与周界环（位于透明 PNG 车体下方，呈现真实前后遮挡） -->
      <svg class="floor-overlay" viewBox="0 0 572 670" aria-hidden="true">
        <!-- 前向（车头/舵轮侧，+Z，3/4 图左上方） -->
        <g v-if="obstacleDir === 'front'" class="avoid-zone danger">
          <path d="M -10 532 L 152 460 L 108 438 L -82 518 Z" class="zone-fill" />
          <path d="M -40 526 Q 38 484 130 452" class="zone-arc a1" />
          <path d="M -72 520 Q 14 474 114 441" class="zone-arc a2" />
        </g>

        <!-- 后向（货叉插齿侧，-Z，3/4 图右下方） -->
        <g v-if="obstacleDir === 'back'" class="avoid-zone danger">
          <path d="M 450 662 L 576 576 L 656 590 L 522 686 Z" class="zone-fill" />
          <path d="M 476 672 Q 558 630 612 583" class="zone-arc a1" />
          <path d="M 506 682 Q 600 638 646 588" class="zone-arc a2" />
        </g>

        <!-- 左侧（车身左侧，+X，3/4 图左下方靠镜头一侧） -->
        <g v-if="obstacleDir === 'left' || obstacleDir === 'side'" class="avoid-zone danger">
          <path d="M 8 548 L 382 664 L 352 694 L -56 570 Z" class="zone-fill" />
          <path d="M -16 558 Q 148 618 360 676" class="zone-arc a1" />
          <path d="M -48 567 Q 124 634 350 690" class="zone-arc a2" />
        </g>

        <!-- 右侧（车身右侧，-X，3/4 图右上方背对镜头一侧） -->
        <g v-if="obstacleDir === 'right' || obstacleDir === 'side'" class="avoid-zone danger">
          <path d="M 194 464 L 542 556 L 616 530 L 232 434 Z" class="zone-fill" />
          <path d="M 218 455 Q 388 492 560 541" class="zone-arc a1" />
          <path d="M 230 440 Q 412 478 602 531" class="zone-arc a2" />
        </g>

        <!-- 360° 整车周界环：老车端无方向避障降级 / 急停 / 人工关避障 -->
        <g v-if="perimeterTone" class="perimeter-zone" :class="perimeterTone">
          <path
            d="M 124 639 L 53 610 L 3 578 L -23 548 L -28 520 L -14 496 L 18 478 L 63 464 L 120 457 L 185 455 L 256 459 L 330 469 L 404 484 L 474 505 L 536 530 L 586 559 L 618 591 L 627 622 L 611 650 L 566 672 L 497 686 L 408 690 L 310 682 L 212 664 Z"
            class="perimeter-fill"
          />
          <path
            d="M 124 639 L 53 610 L 3 578 L -23 548 L -28 520 L -14 496 L 18 478 L 63 464 L 120 457 L 185 455 L 256 459 L 330 469 L 404 484 L 474 505 L 536 530 L 586 559 L 618 591 L 627 622 L 611 650 L 566 672 L 497 686 L 408 690 L 310 682 L 212 664 Z"
            class="perimeter-ring"
          />
        </g>

        <!-- 充电态能量流环（仅在线时显示） -->
        <g v-if="online && charging" class="charge-zone">
          <ellipse cx="278" cy="566" rx="260" ry="92" class="charge-ring" />
        </g>
      </svg>

      <img :src="heroSrc" alt="车辆示意图" class="hero-img" />

      <!-- Layer 3：顶部雷达环与防遮挡方向标注 -->
      <svg class="sensor-overlay" viewBox="0 0 572 670" aria-hidden="true">
        <!-- 顶部雷达定位环（对齐顶塔位置 x=102, y=48） -->
        <g class="lidar-ring" :class="locRingTone">
          <circle cx="102" cy="48" r="22" class="ring-core" />
          <circle cx="102" cy="48" r="40" class="ring-pulse" />
          <g v-if="showCallout && locRingTone !== 'ok'" class="callout">
            <line x1="138" y1="42" x2="204" y2="30" />
            <rect x="204" y="10" width="136" height="38" rx="12" />
            <text x="272" y="34">{{ locRingTone === 'danger' ? '定位丢失' : '定位偏低' }}</text>
          </g>
        </g>

        <!-- 四向/侧向避障防遮挡浮窗标注 -->
        <g v-if="showCallout && obstacleCallout" class="obs-callout">
          <line
            :x1="obstacleCallout.ax"
            :y1="obstacleCallout.ay"
            :x2="obstacleCallout.lx"
            :y2="obstacleCallout.ly"
          />
          <circle :cx="obstacleCallout.ax" :cy="obstacleCallout.ay" r="6" />
          <rect :x="obstacleCallout.bx" :y="obstacleCallout.by" width="136" height="38" rx="12" />
          <text :x="obstacleCallout.bx + 68" :y="obstacleCallout.by + 25">{{ obstacleCallout.label }}</text>
        </g>
      </svg>
    </div>
  </div>
</template>

<script lang="ts">
let haloUid = 0
</script>

<script setup lang="ts">
import { computed } from 'vue'
import type { ObstacleDir } from '@/utils/truckState'
import heroLightUrl from '@/assets/vehicle/hero-light.png'
import heroDarkUrl from '@/assets/vehicle/hero-dark.png'

const props = withDefaults(
  defineProps<{
    theme: 'light' | 'dark'
    tone: 'accent' | 'ok' | 'warn' | 'danger' | 'muted'
    obstacleDir: ObstacleDir | null
    perimeterTone: 'danger' | 'warn' | null
    locRingTone: 'ok' | 'warn' | 'danger'
    charging?: boolean
    online?: boolean
    showCallout?: boolean
  }>(),
  {
    charging: false,
    online: true,
    showCallout: true
  }
)

const haloId = `hmi-halo-fill-${++haloUid}`
const heroSrc = computed(() => (props.theme === 'dark' ? heroDarkUrl : heroLightUrl))

const OBSTACLE_CALLOUTS: Partial<
  Record<ObstacleDir, { ax: number; ay: number; lx: number; ly: number; bx: number; by: number; label: string }>
> = {
  front: { ax: 16, ay: 472, lx: 12, ly: 404, bx: -56, by: 366, label: '前向避障' },
  back: { ax: 562, ay: 626, lx: 534, ly: 528, bx: 466, by: 490, label: '后向避障' },
  left: { ax: 122, ay: 632, lx: 64, ly: 638, bx: -72, by: 619, label: '左侧避障' },
  right: { ax: 410, ay: 474, lx: 446, ly: 414, bx: 378, by: 376, label: '右侧避障' },
  side: { ax: 410, ay: 474, lx: 446, ly: 414, bx: 378, by: 376, label: '侧向避障' }
}

const obstacleCallout = computed(() => (props.obstacleDir ? OBSTACLE_CALLOUTS[props.obstacleDir] ?? null : null))
</script>

<style scoped>
.hero-wrap {
  position: relative;
  flex: 1;
  width: 100%;
  height: 100%;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0 0 10px;
  box-sizing: border-box;
}

.platform-halo {
  position: absolute;
  bottom: 2px;
  left: 50%;
  width: 98%;
  max-width: 420px;
  transform: translateX(-50%);
  color: var(--hmi-accent);
  pointer-events: none;
}

.hero-wrap.tone-ok .platform-halo { color: var(--hmi-ok); }
.hero-wrap.tone-warn .platform-halo { color: var(--hmi-warn); }
.hero-wrap.tone-danger .platform-halo {
  color: var(--hmi-danger);
  animation: halo-pulse 1.6s ease-in-out infinite;
}
.hero-wrap.tone-muted .platform-halo { color: var(--hmi-muted); opacity: 0.45; }

@keyframes halo-pulse {
  0%, 100% { opacity: 0.65; }
  50% { opacity: 1; }
}

.vehicle-box {
  position: relative;
  z-index: 1;
  height: 100%;
  max-width: 92%;
  aspect-ratio: 572 / 670;
  display: flex;
  align-items: center;
  justify-content: center;
}

.hero-img {
  position: relative;
  z-index: 2;
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}

.floor-overlay,
.sensor-overlay {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  overflow: visible;
  pointer-events: none;
}

.floor-overlay { z-index: 1; }
.sensor-overlay { z-index: 3; }

.obs-callout line {
  stroke: #dc2626;
  stroke-width: 2.6;
}
.obs-callout circle {
  fill: #dc2626;
}
.obs-callout rect {
  fill: #dc2626;
}
.obs-callout text {
  fill: #ffffff;
  font-size: 20px;
  font-weight: 800;
  text-anchor: middle;
}

.perimeter-zone .perimeter-fill {
  fill: var(--hmi-danger);
  opacity: 0.12;
}
.perimeter-zone .perimeter-ring {
  fill: none;
  stroke: var(--hmi-danger);
  stroke-width: 4;
  stroke-linejoin: round;
  animation: sensor-blink 1.2s ease-in-out infinite;
}
.perimeter-zone.warn .perimeter-fill {
  fill: var(--hmi-warn);
  opacity: 0.09;
}
.perimeter-zone.warn .perimeter-ring {
  stroke: var(--hmi-warn);
  stroke-dasharray: 16 12;
  animation: none;
}

.lidar-ring .ring-core {
  fill: none;
  stroke: var(--hmi-accent);
  stroke-width: 2.5;
  opacity: 0.25;
}
.lidar-ring .ring-pulse {
  fill: none;
  stroke: var(--hmi-accent);
  stroke-width: 2;
  opacity: 0.14;
}
.lidar-ring.warn .ring-core,
.lidar-ring.warn .ring-pulse {
  stroke: var(--hmi-warn);
  opacity: 0.85;
  animation: sensor-blink 1.5s ease-in-out infinite;
}
.lidar-ring.danger .ring-core,
.lidar-ring.danger .ring-pulse {
  stroke: var(--hmi-danger);
  opacity: 0.95;
  animation: sensor-blink 1.1s ease-in-out infinite;
}

.lidar-ring .callout line {
  stroke: #dc2626;
  stroke-width: 2.4;
}
.lidar-ring.warn .callout line { stroke: #f59e0b; }
.lidar-ring .callout rect { fill: #dc2626; }
.lidar-ring.warn .callout rect { fill: #f59e0b; }
.lidar-ring .callout text {
  fill: #ffffff;
  font-size: 20px;
  font-weight: 800;
  text-anchor: middle;
}
.lidar-ring.warn .callout text { fill: #18181b; }

.avoid-zone .zone-fill {
  fill: var(--hmi-danger);
  opacity: 0.22;
}
.avoid-zone .zone-arc {
  fill: none;
  stroke: var(--hmi-danger);
  stroke-width: 4;
  stroke-linecap: round;
  animation: sensor-blink 1.1s ease-in-out infinite;
}
.avoid-zone .a2 { animation-delay: 0.28s; }

.charge-ring {
  fill: none;
  stroke: var(--hmi-ok);
  stroke-width: 3.5;
  stroke-dasharray: 18 12;
  opacity: 0.78;
  animation: sensor-blink 2s ease-in-out infinite;
}

@keyframes sensor-blink {
  0%, 100% { opacity: 0.35; }
  50% { opacity: 1; }
}

@media (prefers-reduced-motion: reduce) {
  .hero-wrap.tone-danger .platform-halo,
  .perimeter-zone .perimeter-ring,
  .lidar-ring.warn .ring-core,
  .lidar-ring.warn .ring-pulse,
  .lidar-ring.danger .ring-core,
  .lidar-ring.danger .ring-pulse,
  .avoid-zone .zone-arc,
  .charge-ring {
    animation: none;
  }
}

/* 车载屏无 GPU 软渲染：静态化装饰脉冲，告警改用 2 阶低频闪烁（~1.5fps 替代 60fps） */
:global([data-hmi-kiosk="1"]) .charge-ring,
:global([data-hmi-kiosk="1"]) .hero-wrap.tone-danger .platform-halo {
  animation: none;
}

:global([data-hmi-kiosk="1"]) .perimeter-zone .perimeter-ring,
:global([data-hmi-kiosk="1"]) .lidar-ring.warn .ring-core,
:global([data-hmi-kiosk="1"]) .lidar-ring.warn .ring-pulse,
:global([data-hmi-kiosk="1"]) .lidar-ring.danger .ring-core,
:global([data-hmi-kiosk="1"]) .lidar-ring.danger .ring-pulse,
:global([data-hmi-kiosk="1"]) .avoid-zone .zone-arc {
  animation-timing-function: steps(2, end);
  animation-duration: 1.4s;
}
</style>
