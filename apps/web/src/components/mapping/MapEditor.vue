<template>
  <div
    class="editor"
    data-testid="map-editor"
    :class="{ 'touch-ui': touchUi, 'theme-light': isLightTheme }"
    :data-scale="scaleText"
    tabindex="0"
    @keydown="onKey"
  >
    <!-- 顶部紧凑动作栏 -->
    <header class="topbar">
      <div class="top-left">
        <button type="button" class="act-btn ghost" data-testid="editor-back" @click="back">
          返回
        </button>
        <div class="title-wrap">
          <strong class="map-title" :title="displayTitle">{{ displayTitle }}</strong>
          <span class="state-pill" :class="saveState" data-testid="save-state">{{ saveLabel }}</span>
          <span v-if="mode === 'vehicle' && currentIsActive" class="active-pill">当前使用</span>
        </div>
      </div>

      <div class="top-right">
        <button
          type="button"
          class="act-btn ghost"
          data-testid="tool-undo"
          :disabled="!canUndo"
          @click="run(() => session?.undo())"
        >
          撤销
        </button>
        <button
          type="button"
          class="act-btn ghost"
          data-testid="tool-redo"
          :disabled="!canRedo"
          @click="run(() => session?.redo())"
        >
          重做
        </button>
        <button
          type="button"
          class="act-btn ghost"
          :class="{ on: showVehicleOverlay && canUseVehiclePose }"
          data-testid="toggle-vehicle-overlay"
          :disabled="!canUseVehiclePose"
          :title="vehiclePoseHint"
          @click="showVehicleOverlay = !showVehicleOverlay; scheduleDraw()"
        >
          车体叠加
        </button>
        <button
          type="button"
          class="act-btn accent-soft"
          data-testid="mark-at-vehicle"
          :disabled="!canUseVehiclePose"
          :title="vehiclePoseHint"
          @click="openMarkVehicleModal"
        >
          按车位打点
        </button>
        <button
          v-if="mode === 'vehicle' && vehicleMapDimension !== '3d'"
          type="button"
          class="act-btn ghost"
          data-testid="save-as-button"
          :disabled="saveState === 'saving'"
          @click="openSaveAs"
        >
          另存为
        </button>
        <button
          type="button"
          class="act-btn primary"
          data-testid="save-button"
          :disabled="saveState === 'saving'"
          @click="save(false)"
        >
          {{ saveButtonText }}
        </button>
      </div>
    </header>

    <!-- 主体：左侧工具轨 + 全屏画布 + 按需右侧抽屉 -->
    <div class="workspace">
      <nav class="rail" data-testid="toolbar" :class="{ collapsed: !toolbarOpen }">
        <template v-if="toolbarOpen">
          <button
            v-for="item in tools"
            :key="item.id"
            type="button"
            class="rail-btn"
            :data-testid="`tool-${item.id}`"
            :class="{ on: tool === item.id && !pending }"
            @click="chooseTool(item.id)"
          >
            <span class="rail-ico">{{ item.icon }}</span>
            <span class="rail-txt">{{ item.label }}</span>
          </button>

          <div class="rail-sep"></div>

          <button
            type="button"
            class="rail-btn"
            data-testid="tool-add-menu"
            :class="{ on: addPanelOpen || !!pending }"
            @click="toggleAddPanel"
          >
            <span class="rail-ico">＋</span>
            <span class="rail-txt">{{ pending ? shortLabel(pending) : '添点' }}</span>
          </button>

          <button
            type="button"
            class="rail-btn"
            data-testid="tool-layers"
            :class="{ on: sidePanel === 'layers' }"
            @click="toggleSidePanel('layers')"
          >
            <span class="rail-ico">▤</span>
            <span class="rail-txt">图层</span>
          </button>

          <button
            type="button"
            class="rail-btn"
            data-testid="tool-transform"
            :class="{ on: sidePanel === 'transform' }"
            @click="openTransform"
          >
            <span class="rail-ico">⟳</span>
            <span class="rail-txt">变换</span>
          </button>

          <button
            type="button"
            class="rail-btn"
            data-testid="tool-align"
            @click="onAlign"
          >
            <span class="rail-ico">⊞</span>
            <span class="rail-txt">对齐</span>
          </button>

          <button
            type="button"
            class="rail-btn danger-ghost"
            data-testid="tool-delete"
            :disabled="!selected || selected.readonly"
            @click="removeSelected"
          >
            <span class="rail-ico">✕</span>
            <span class="rail-txt">删除</span>
          </button>

          <button
            type="button"
            class="rail-btn subtle"
            data-testid="tool-collapse"
            @click="collapse"
          >
            <span class="rail-ico">‹</span>
            <span class="rail-txt">收起</span>
          </button>
        </template>
        <button
          v-else
          type="button"
          class="rail-btn"
          data-testid="tool-expand"
          @click="toolbarOpen = true"
        >
          <span class="rail-ico">›</span>
          <span class="rail-txt">展开</span>
        </button>
      </nav>

      <!-- 画布视口 -->
      <div ref="stageRef" class="stage">
        <canvas
          ref="canvas"
          class="editor-canvas"
          data-testid="editor-canvas"
          :style="{ cursor: canvasCursor }"
          @pointerdown="onDown"
          @pointermove="onMove"
          @pointerup="onUp"
          @pointercancel="onUp"
          @wheel.prevent="onWheel"
          @contextmenu.prevent
        ></canvas>

        <!-- 悬停/长按提示 -->
        <div
          v-if="hoverText"
          class="hover"
          data-testid="hover-label"
          :style="{ left: `${hoverAt.x + 14}px`, top: `${hoverAt.y + 14}px` }"
        >
          {{ hoverText }}
        </div>

        <!-- 顶部浮动操作提示条 -->
        <div v-if="modeHint" class="hint-banner" :class="{ shifted: drawerVisible }" data-testid="editor-hint">
          <span>{{ modeHint }}</span>
          <div v-if="tool === 'link'" class="link-opts">
            <button
              type="button"
              class="chip-btn"
              :class="{ on: linkBidirectional }"
              @click="linkBidirectional = !linkBidirectional"
            >
              {{ linkBidirectional ? '双向连线' : '单向连线' }}
            </button>
            <button
              type="button"
              class="chip-btn"
              :class="{ on: linkPosture === 'F' }"
              @click="linkPosture = 'F'"
            >
              前进 F
            </button>
            <button
              type="button"
              class="chip-btn"
              :class="{ on: linkPosture === 'B' }"
              @click="linkPosture = 'B'"
            >
              倒车 B
            </button>
            <button
              v-if="linkFromUid"
              type="button"
              class="chip-btn"
              @click="linkFromUid = ''; scheduleDraw()"
            >
              取消起点
            </button>
          </div>
          <div v-if="sidePanel === 'transform'" class="link-opts">
            <button
              v-if="!straightenMode"
              type="button"
              class="chip-btn"
              :class="{ on: transformCanvasMode === 'move' }"
              data-testid="transform-mode-move"
              @click="transformCanvasMode = 'move'; scheduleDraw()"
            >
              拖地图
            </button>
            <button
              v-if="!straightenMode"
              type="button"
              class="chip-btn"
              :class="{ on: transformCanvasMode === 'pan' }"
              data-testid="transform-mode-pan"
              @click="transformCanvasMode = 'pan'; scheduleDraw()"
            >
              拖画布
            </button>
            <button
              type="button"
              class="chip-btn"
              :class="{ on: straightenMode }"
              :disabled="rotationLocked90"
              :title="rotationLocked90 ? '存在定位区或安全区时仅支持 90° 倍数旋转' : '沿一面墙点两点自动拉平'"
              @click="toggleStraightenMode"
            >
              {{ straightenMode ? '取消拉线' : '拉线摆正' }}
            </button>
          </div>
          <button
            v-if="pending"
            type="button"
            class="chip-btn"
            @click="pending = ''; addPanelOpen = false"
          >
            取消放置
          </button>
        </div>

        <!-- 浮动消息条 -->
        <div v-if="message" class="toast" :class="{ shifted: drawerVisible, 'below-hint': !!modeHint }" data-testid="editor-message">
          <span>{{ message }}</span>
          <button type="button" class="toast-close" @click="message = ''">×</button>
        </div>

        <!-- 底部浮动：画笔/橡皮/画墙尺寸条 -->
        <div v-if="isStrokeTool" class="float-bar brush-bar" data-testid="brush-bar">
          <span class="bar-label">{{ tool === 'eraser' ? '橡皮直径' : tool === 'line' ? '墙体宽度' : '画笔直径' }}</span>
          <div class="preset-row">
            <button
              v-for="preset in BRUSH_PRESETS"
              :key="preset"
              type="button"
              class="chip-btn"
              :class="{ on: diameter === preset }"
              @click="diameter = preset"
            >
              {{ preset >= 1000 ? `${preset / 1000}m` : `${preset / 10}cm` }}
            </button>
          </div>
          <input
            class="brush-slider"
            type="range"
            :min="stepMm"
            :max="2000"
            :step="stepMm"
            v-model.number="diameter"
            @change="snapDiameter"
          />
          <label class="num-wrap">
            <input
              data-testid="diameter"
              type="number"
              :step="stepMm"
              :min="stepMm"
              :max="2000"
              v-model.number="diameter"
              @change="snapDiameter"
            />
            <span>mm</span>
          </label>
        </div>

        <!-- 底部浮动：添加对象选择器 -->
        <div v-if="addPanelOpen" class="float-bar add-bar" data-testid="add-panel">
          <div class="add-group">
            <span class="bar-label">业务点位</span>
            <div class="add-chips">
              <button
                v-for="group in PLACE_GROUPS"
                :key="group"
                type="button"
                class="chip-btn"
                :data-testid="`add-${group}`"
                :class="{ on: pending === group }"
                @click="pickPendingGroup(group)"
              >
                {{ label(group) }}
              </button>
            </div>
          </div>
          <div class="add-group">
            <span class="bar-label">地标特征</span>
            <div class="add-chips">
              <button
                v-for="group in FEATURE_GROUPS"
                :key="group"
                type="button"
                class="chip-btn"
                :data-testid="`add-${group}`"
                :class="{ on: pending === group }"
                @click="pickPendingGroup(group)"
              >
                {{ label(group) }}
              </button>
            </div>
          </div>
          <div class="add-group">
            <span class="bar-label">定位区域</span>
            <div class="add-chips">
              <button
                v-for="group in ZONE_GROUPS"
                :key="group"
                type="button"
                class="chip-btn"
                :data-testid="`add-${group}`"
                :class="{ on: pending === group }"
                @click="pickPendingGroup(group)"
              >
                {{ label(group) }}
              </button>
            </div>
          </div>
        </div>

        <!-- 左下角：比例尺与统计 -->
        <div class="scale-hud" aria-hidden="true">
          <div class="scale-bar" :style="{ width: `${scaleBar.px}px` }"></div>
          <span class="scale-txt">{{ scaleBar.label }}</span>
          <span class="stats-txt">障碍 {{ pointCountText }} · 点位 {{ objectCountText }}</span>
        </div>

        <!-- 右下角：大号触屏缩放与定位键 -->
        <div class="zoom-fab" :class="{ shifted: drawerVisible }">
          <button type="button" class="fab-btn" data-testid="tool-zoom-in" title="放大" @click="zoomBy(1.25)">＋</button>
          <button type="button" class="fab-btn" data-testid="tool-zoom-out" title="缩小" @click="zoomBy(0.8)">－</button>
          <button type="button" class="fab-btn txt" data-testid="tool-fit" title="适配整图" @click="fit">适配</button>
          <button
            v-if="canUseVehiclePose"
            type="button"
            class="fab-btn txt"
            data-testid="tool-center-robot"
            title="定位到本车"
            @click="centerOnRobot"
          >
            本车
          </button>
        </div>
      </div>

      <!-- 按需滑出的右侧抽屉（属性 / 图层 / 整图变换） -->
      <aside v-if="drawerVisible" class="drawer">
        <!-- 图层面板 -->
        <section v-if="sidePanel === 'layers'" class="drawer-body" data-testid="layers-panel">
          <div class="drawer-head">
            <strong>图层显示</strong>
            <button type="button" class="icon-close" @click="sidePanel = ''">×</button>
          </div>
          <div class="btn-row">
            <button type="button" class="mini-btn" data-testid="layer-all-on" @click="setLayers(true)">全部显示</button>
            <button type="button" class="mini-btn" data-testid="layer-all-off" @click="setLayers(false)">全部隐藏</button>
          </div>
          <label class="layer-item highlight">
            <input
              type="checkbox"
              data-testid="layer-safety-areas"
              :checked="showSafetyAreas"
              @change="showSafetyAreas = ($event.target as HTMLInputElement).checked; scheduleDraw()"
            />
            <span>车端安全区（只读保护，{{ safetyAreaCount }}）</span>
          </label>
          <label class="layer-item">
            <input
              type="checkbox"
              :checked="showGrid"
              @change="showGrid = ($event.target as HTMLInputElement).checked; scheduleDraw()"
            />
            <span>参考网格与原点坐标轴</span>
          </label>
          <div class="layer-list">
            <label v-for="group in addGroups" :key="`layer-${group}`" class="layer-item">
              <input
                type="checkbox"
                :data-testid="`layer-${group}`"
                :checked="layers[group] !== false"
                @change="toggleLayer(group, $event)"
              />
              <span>{{ label(group) }}</span>
            </label>
          </div>
        </section>

        <!-- 整图变换面板 -->
        <form
          v-else-if="sidePanel === 'transform'"
          class="drawer-body transform-drawer"
          data-testid="transform-form"
          @submit.prevent="applyTransform"
        >
          <div class="drawer-head">
            <strong>整图变换</strong>
            <button type="button" class="icon-close" @click="closeTransformPanel()">×</button>
          </div>

          <!-- 实时范围与象限状态 -->
          <div v-if="previewBounds" class="bounds-card" data-testid="transform-bounds">
            <div class="bounds-head">
              <span class="bounds-title">预览范围</span>
              <span
                class="quad-pill"
                :class="previewInFirstQuadrant ? 'ok' : 'warn'"
                data-testid="transform-quadrant-state"
              >
                {{ previewInFirstQuadrant ? '✓ 第一象限' : '⚠ 含负坐标' }}
              </span>
            </div>
            <div class="bounds-grid">
              <span>X: {{ formatMeters(previewBounds.minX) }} ~ {{ formatMeters(previewBounds.maxX) }} m</span>
              <span>Y: {{ formatMeters(previewBounds.minY) }} ~ {{ formatMeters(previewBounds.maxY) }} m</span>
            </div>
          </div>

          <p v-if="rotationLocked90" class="drawer-warn" data-testid="transform-zone-lock">
            存在定位区或安全区，旋转已锁定为 90° 倍数。
          </p>
          <p v-if="transformAngleInvalid" class="modal-err" data-testid="transform-angle-err">
            当前角度非 90° 倍数，请调整为 90° 的整数倍。
          </p>

          <!-- 旋转支点与原图虚影 -->
          <div class="pivot-bar">
            <div class="seg-group" role="group" aria-label="旋转中心">
              <button
                type="button"
                class="seg-btn"
                data-testid="transform-pivot-center"
                :class="{ on: transformPivotMode === 'center' }"
                @click="setTransformPivotMode('center')"
              >
                绕图中心
              </button>
              <button
                type="button"
                class="seg-btn"
                data-testid="transform-pivot-origin"
                :class="{ on: transformPivotMode === 'origin' }"
                @click="setTransformPivotMode('origin')"
              >
                绕原点(0,0)
              </button>
            </div>
            <button
              type="button"
              class="mini-btn ghost-toggle"
              data-testid="transform-ghost-toggle"
              :class="{ on: showTransformGhost }"
              @click="showTransformGhost = !showTransformGhost; scheduleDraw()"
            >
              原图虚影
            </button>
          </div>

          <label class="field">
            <span>X 平移 (mm)</span>
            <input data-testid="transform-x" v-model="tx" inputmode="decimal" />
          </label>
          <div class="step-row">
            <button type="button" class="step-btn" @click="nudgeTransformAxis('x', -500)">-500</button>
            <button type="button" class="step-btn" @click="nudgeTransformAxis('x', -50)">-50</button>
            <button type="button" class="step-btn" @click="nudgeTransformAxis('x', 50)">+50</button>
            <button type="button" class="step-btn" @click="nudgeTransformAxis('x', 500)">+500</button>
          </div>

          <label class="field">
            <span>Y 平移 (mm)</span>
            <input data-testid="transform-y" v-model="ty" inputmode="decimal" />
          </label>
          <div class="step-row">
            <button type="button" class="step-btn" @click="nudgeTransformAxis('y', -500)">-500</button>
            <button type="button" class="step-btn" @click="nudgeTransformAxis('y', -50)">-50</button>
            <button type="button" class="step-btn" @click="nudgeTransformAxis('y', 50)">+50</button>
            <button type="button" class="step-btn" @click="nudgeTransformAxis('y', 500)">+500</button>
          </div>

          <label class="field">
            <span>旋转角度 (°) · 拖黄色圆环旋转</span>
            <input data-testid="transform-yaw" v-model="yawDeg" inputmode="decimal" />
          </label>
          <input
            class="yaw-slider"
            data-testid="transform-yaw-slider"
            type="range"
            min="-180"
            max="180"
            :step="rotationLocked90 ? 90 : 0.5"
            :value="previewYawDeg"
            @input="onYawSliderInput"
          />
          <div class="btn-row">
            <button type="button" class="mini-btn" data-testid="transform-rot-m90" @click="nudgeTransformYaw(-90)">-90°</button>
            <button type="button" class="mini-btn" data-testid="transform-rot-p90" @click="nudgeTransformYaw(90)">+90°</button>
            <button type="button" class="mini-btn" data-testid="transform-rot-180" @click="nudgeTransformYaw(180)">180°</button>
          </div>
          <div v-if="!rotationLocked90" class="step-row six">
            <button type="button" class="step-btn" @click="nudgeTransformYaw(-5)">-5°</button>
            <button type="button" class="step-btn" @click="nudgeTransformYaw(-1)">-1°</button>
            <button type="button" class="step-btn" @click="nudgeTransformYaw(-0.5)">-0.5°</button>
            <button type="button" class="step-btn" @click="nudgeTransformYaw(0.5)">+0.5°</button>
            <button type="button" class="step-btn" @click="nudgeTransformYaw(1)">+1°</button>
            <button type="button" class="step-btn" @click="nudgeTransformYaw(5)">+5°</button>
          </div>

          <div class="quick-tools">
            <button
              type="button"
              class="mini-btn"
              data-testid="transform-straighten"
              :class="{ on: straightenMode }"
              :disabled="rotationLocked90"
              :title="rotationLocked90 ? '存在定位区或安全区时仅支持 90° 倍数旋转' : '在画布上沿墙面点两点，自动旋转拉平'"
              @click="toggleStraightenMode"
            >
              拉线摆正
            </button>
            <button
              type="button"
              class="mini-btn"
              data-testid="transform-first-quadrant"
              @click="snapPreviewToFirstQuadrant"
            >
              贴齐第一象限
            </button>
            <button
              type="button"
              class="mini-btn"
              data-testid="transform-reset"
              :disabled="!hasTransformPreviewDelta"
              @click="resetTransformPreview"
            >
              重置
            </button>
          </div>

          <div class="drawer-foot">
            <button
              type="submit"
              class="act-btn primary"
              data-testid="transform-apply"
              :disabled="!canApplyTransform"
            >
              应用变换
            </button>
            <button type="button" class="act-btn ghost" @click="closeTransformPanel()">关闭</button>
          </div>
        </form>

        <!-- 对象属性面板 -->
        <form
          v-else-if="selected"
          class="drawer-body"
          data-testid="property-panel"
          @submit.prevent="applyProps"
        >
          <div class="drawer-head">
            <strong>{{ label(selected.group) }}</strong>
            <button type="button" class="icon-close" @click="selectedId = ''; scheduleDraw()">×</button>
          </div>

          <label class="field">
            <span>名称</span>
            <input data-testid="prop-name" v-model="draft.name" />
          </label>

          <div class="field-grid">
            <label class="field">
              <span>{{ selected.kind === 'zone' ? '角点1 X' : 'X (mm)' }}</span>
              <input data-testid="prop-x" v-model="draft.x" inputmode="decimal" />
            </label>
            <label class="field">
              <span>{{ selected.kind === 'zone' ? '角点1 Y' : 'Y (mm)' }}</span>
              <input data-testid="prop-y" v-model="draft.y" inputmode="decimal" />
            </label>
          </div>

          <div v-if="selected.kind === 'zone'" class="field-grid">
            <label class="field">
              <span>角点2 X</span>
              <input data-testid="prop-x2" v-model="draft.x2" inputmode="decimal" />
            </label>
            <label class="field">
              <span>角点2 Y</span>
              <input data-testid="prop-y2" v-model="draft.y2" inputmode="decimal" />
            </label>
          </div>

          <template v-if="selected.kind !== 'feature-line' && selected.kind !== 'zone'">
            <label class="field">
              <span>朝向 (°) · 可拖画布圆柄旋转</span>
              <input
                data-testid="prop-yaw"
                v-model="draft.yaw"
                inputmode="decimal"
                :disabled="selected.kind === 'reflector' || selected.kind === 'pole'"
              />
            </label>
            <div v-if="selected.kind !== 'reflector' && selected.kind !== 'pole'" class="btn-row">
              <button type="button" class="mini-btn" @click="setQuickYaw(0)">0°</button>
              <button type="button" class="mini-btn" @click="setQuickYaw(90)">90°</button>
              <button type="button" class="mini-btn" @click="setQuickYaw(180)">180°</button>
              <button type="button" class="mini-btn" @click="setQuickYaw(-90)">-90°</button>
              <button type="button" class="mini-btn" @click="nudgeYaw(15)">+15°</button>
            </div>
          </template>

          <label v-if="selected.kind === 'goal'" class="check-row">
            <input data-testid="prop-pass" type="checkbox" v-model="draft.pass" />
            <span>允许穿过</span>
          </label>

          <label v-if="selected.kind === 'path'" class="check-row">
            <input data-testid="prop-lift-warehouse" type="checkbox" v-model="draft.liftWarehouse" />
            <span>堆高库位（LiftWarehouse）</span>
          </label>

          <!-- 路径点连接：默认简洁视图，高级贝塞尔参数折叠 -->
          <div v-if="selected.kind === 'path'" class="conn-section" data-testid="connections">
            <div class="conn-head">
              <span>路径连接（{{ draft.connections.length }}）</span>
              <button type="button" class="mini-btn" @click="startVisualLinkFromSelected">
                画布点选连线
              </button>
            </div>

            <div v-for="(conn, index) in draft.connections" :key="index" class="conn-card">
              <div class="conn-top">
                <input :data-testid="`conn-name-${index}`" v-model="conn.name" placeholder="目标点名" />
                <select v-model="conn.postureDir" class="dir-select" title="行驶方向">
                  <option value="F">前进 F</option>
                  <option value="B">倒车 B</option>
                  <option value="O">任意 O</option>
                </select>
                <button type="button" class="mini-btn danger" @click="draft.connections.splice(index, 1)">删</button>
              </div>
              <details class="conn-adv">
                <summary>高级参数（代价 / 贝塞尔）</summary>
                <div class="conn-adv-grid">
                  <input :data-testid="`conn-cost-${index}`" v-model="conn.cost" placeholder="cost (mm)" />
                  <input :data-testid="`conn-posture-${index}`" v-model="conn.posture" placeholder="posture" />
                  <input :data-testid="`conn-type-${index}`" v-model="conn.type" placeholder="type (0直线/1曲线)" />
                  <input :data-testid="`conn-x1-${index}`" v-model="conn.x1" placeholder="x1" />
                  <input :data-testid="`conn-y1-${index}`" v-model="conn.y1" placeholder="y1" />
                  <input :data-testid="`conn-x2-${index}`" v-model="conn.x2" placeholder="x2" />
                  <input :data-testid="`conn-y2-${index}`" v-model="conn.y2" placeholder="y2" />
                </div>
              </details>
            </div>

            <button
              type="button"
              class="mini-btn full"
              data-testid="conn-add"
              @click="draft.connections.push({ name: '', cost: '', posture: '', postureDir: 'F', type: '0', x1: '', y1: '', x2: '', y2: '' })"
            >
              ＋ 手动添加连接
            </button>
          </div>

          <div class="drawer-foot">
            <button type="submit" class="act-btn primary" data-testid="prop-apply">更新属性</button>
            <button type="button" class="act-btn ghost" data-testid="prop-locate" @click="locate">定位</button>
            <button type="button" class="act-btn danger-btn" data-testid="prop-delete" @click="removeSelected">删除</button>
          </div>
        </form>
      </aside>
    </div>

    <!-- 按当前车位打点弹窗 -->
    <div v-if="markModalOpen" class="modal-mask" @click.self="markModalOpen = false">
      <div class="modal-card" data-testid="mark-vehicle-modal">
        <h3>按当前车位打点</h3>
        <p class="modal-sub">
          当前车位：X {{ Math.round(robot.pose[0]) }} mm，Y {{ Math.round(robot.pose[1]) }} mm，朝向 {{ robot.pose[2].toFixed(1) }}°
        </p>
        <div class="type-row">
          <button
            v-for="g in PLACE_GROUPS"
            :key="g"
            type="button"
            class="chip-btn lg"
            :class="{ on: markGroup === g }"
            @click="markGroup = g; markName = session?.generateUniqueName(g) || ''"
          >
            {{ label(g) }}
          </button>
        </div>
        <label class="field">
          <span>点位名称</span>
          <input data-testid="mark-vehicle-name" v-model="markName" placeholder="例如 p10 / 充电桩" />
        </label>
        <div class="modal-foot">
          <button type="button" class="act-btn ghost" @click="markModalOpen = false">取消</button>
          <button type="button" class="act-btn primary" data-testid="mark-vehicle-confirm" @click="confirmMarkAtVehicle">
            确认打点
          </button>
        </div>
      </div>
    </div>

    <!-- 另存为弹窗（车端正式地图模式） -->
    <div v-if="saveAsModalOpen" class="modal-mask" @click.self="saveAsModalOpen = false; saveAsError = ''">
      <div class="modal-card" data-testid="save-as-modal">
        <h3>另存为车端地图</h3>
        <p class="modal-sub">新地图将保存到车端地图目录，原地图不受影响。</p>
        <label class="field">
          <span>新地图名称（自动补齐 .json）</span>
          <input data-testid="save-as-name" v-model="saveAsName" placeholder="例如 warehouse-v2.json" @input="saveAsError = ''" />
        </label>
        <label class="check-row">
          <input type="checkbox" v-model="saveAsActivate" />
          <span>保存后立即设为当前地图并重载车端</span>
        </label>
        <p v-if="saveAsError" class="modal-err" data-testid="save-as-error">{{ saveAsError }}</p>
        <div class="modal-foot">
          <button type="button" class="act-btn ghost" @click="saveAsModalOpen = false; saveAsError = ''">取消</button>
          <button type="button" class="act-btn primary" data-testid="save-as-confirm" @click="confirmSaveAs">
            确认另存为
          </button>
        </div>
      </div>
    </div>

    <!-- 保存当前地图后的车端重载提示弹窗 -->
    <div v-if="reloadPromptOpen" class="modal-mask" @click.self="reloadPromptOpen = false; reloadError = ''">
      <div class="modal-card" data-testid="reload-prompt-modal">
        <h3>当前地图已保存</h3>
        <p class="modal-sub">
          「{{ displayTitle }}」是车辆正在使用的地图（已自动备份旧版本）。是否立即刷新车端缓存与全界面地图显示？
        </p>
        <p v-if="reloadError" class="modal-err" data-testid="reload-prompt-error">{{ reloadError }}</p>
        <div class="modal-foot">
          <button type="button" class="act-btn ghost" @click="reloadPromptOpen = false; reloadError = ''">稍后再说</button>
          <button
            type="button"
            class="act-btn primary"
            data-testid="reload-prompt-confirm"
            :disabled="reloading"
            @click="triggerActiveReload"
          >
            {{ reloading ? '重载中...' : '立即重载车端' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import { saveMapRevision } from '@/api/mapping'
import { activateVehicleMap, saveVehicleMap, saveVehicleMapAs } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'
import {
  FEATURE_GROUPS,
  PLACE_GROUPS,
  ZONE_GROUPS,
  groupLabel,
  type Pt,
  type Sem
} from '@/editor/umclObjects'
import {
  ALL_ADD_GROUPS,
  DEFAULT_FIRST_QUADRANT_MARGIN_MM,
  MapEditorSession,
  applyRigidPoint,
  computeHullBounds,
  computeLineStraightenDeltaDeg,
  isQuarterAngleDeg,
  normalizeAngleDeg,
  objectCenter,
  originRigidToPivotTransform,
  pivotTransformToOriginRigid,
  rotatePoint,
  type Rigid
} from '@/editor/mapEditorSession'

const props = withDefaults(
  defineProps<{
    mode?: 'draft' | 'vehicle'
    projectId?: string
    vehicleMapName?: string
    vehicleMapDimension?: '2d' | '3d'
    isActiveMap?: boolean
    name: string
    map: Record<string, any>
    transform?: { txMm: number; tyMm: number; yawRad: number }
    touchUi?: boolean
  }>(),
  {
    mode: 'draft',
    projectId: '',
    vehicleMapName: '',
    vehicleMapDimension: '2d',
    isActiveMap: false,
    transform: () => ({ txMm: 0, tyMm: 0, yawRad: 0 }),
    touchUi: false
  }
)

const emit = defineEmits<{
  saved: [payload: { projectId: string; name: string; reloaded?: boolean; savedAs?: boolean }]
  back: []
}>()

const robot = useRobotStore()
const hmi = useHmiStore()

const stageRef = ref<HTMLDivElement | null>(null)
const canvas = ref<HTMLCanvasElement | null>(null)
const session = ref<MapEditorSession | null>(null)
const sessionTick = ref(0)
const currentVehicleMapName = ref('')
const currentDisplayName = ref('')
const currentIsActive = ref(false)

const tool = ref<'pointer' | 'link' | 'eraser' | 'brush' | 'line' | 'box'>('pointer')
const toolbarOpen = ref(true)
const sidePanel = ref<'' | 'layers' | 'transform'>('')
const addPanelOpen = ref(false)
const pending = ref('')
const diameter = ref(600)
const layers = reactive<Record<string, boolean>>({})
const showSafetyAreas = ref(true)
const showGrid = ref(true)
const showVehicleOverlay = ref(false)
const selectedId = ref('')
const linkFromUid = ref('')
const linkBidirectional = ref(true)
const linkPosture = ref<'F' | 'B'>('F')

const hoverText = ref('')
const hoverAt = reactive({ x: 0, y: 0 })
const message = ref('')
const saveState = ref<'saved' | 'unsaved' | 'saving'>('saved')
const tx = ref('0')
const ty = ref('0')
const yawDeg = ref('0')
const transformPivotMode = ref<'center' | 'origin'>('center')
const showTransformGhost = ref(true)
const transformCanvasMode = ref<'move' | 'pan'>('move')
const straightenMode = ref(false)
const straightenStart = ref<Pt | null>(null)
const spacePressed = ref(false)
const transformHoverPart = ref<'' | 'move' | 'move-x' | 'move-y' | 'rotate'>('')

const markModalOpen = ref(false)
const markGroup = ref<string>('PathPoint')
const markName = ref('')

const saveAsModalOpen = ref(false)
const saveAsName = ref('')
const saveAsActivate = ref(false)
const saveAsError = ref('')

const reloadPromptOpen = ref(false)
const reloading = ref(false)
const reloadError = ref('')

type DraftConn = {
  name: string
  cost: string
  posture: string
  postureDir: 'F' | 'B' | 'O'
  type: string
  x1: string
  y1: string
  x2: string
  y2: string
  extra?: Record<string, unknown>
}

const draft = reactive({
  name: '',
  x: '',
  y: '',
  yaw: '',
  x2: '',
  y2: '',
  pass: false,
  liftWarehouse: false,
  connections: [] as DraftConn[]
})

const BRUSH_PRESETS = [100, 300, 600, 1000]
const tools = [
  { id: 'pointer' as const, icon: '↖', label: '浏览' },
  { id: 'link' as const, icon: '⛓', label: '连线' },
  { id: 'eraser' as const, icon: '⌫', label: '橡皮' },
  { id: 'brush' as const, icon: '✎', label: '障碍' },
  { id: 'line' as const, icon: '╱', label: '画墙' },
  { id: 'box' as const, icon: '▭', label: '框删' }
]
const addGroups = ALL_ADD_GROUPS

const view = { cx: 0, cy: 0, scale: 0.1 }
const scaleText = ref('0.1000')
const touchUi = computed(() => !!props.touchUi)
const isLightTheme = computed(() => touchUi.value && hmi.settings.theme === 'light')
const displayTitle = computed(() => currentDisplayName.value || currentVehicleMapName.value || props.name || '未命名地图')
const robotOnline = computed(() => robot.connected || robot.lastUpdate > 0)
const canUseVehiclePose = computed(
  () => props.mode === 'vehicle' && currentIsActive.value && robotOnline.value
)
const vehiclePoseHint = computed(() => {
  if (!robotOnline.value) return '车端未在线'
  if (props.mode !== 'vehicle' || !currentIsActive.value) {
    return '仅编辑当前生效地图时开放车体叠加与车位打点，防止跨坐标系误标'
  }
  return '基于当前车辆定位实时叠加与打点'
})

const stepMm = computed(() => session.value?.resolution || 50)
const isStrokeTool = computed(() => tool.value === 'eraser' || tool.value === 'brush' || tool.value === 'line')
const selected = computed(() => {
  void sessionTick.value
  return session.value?.objects.find((object) => object.uid === selectedId.value)
})
const drawerVisible = computed(() => !!sidePanel.value || !!selected.value)
const canUndo = computed(() => {
  void sessionTick.value
  return !!session.value?.canUndo
})
const canRedo = computed(() => {
  void sessionTick.value
  return !!session.value?.canRedo
})
const safetyAreaCount = computed(() => {
  void sessionTick.value
  return (session.value?.objects || []).filter((o) => o.kind === 'safety-area').length
})
const pointCountText = computed(() => {
  void sessionTick.value
  const n = session.value?.points.length || 0
  return n >= 10000 ? `${(n / 10000).toFixed(1)}万` : String(n)
})
const objectCountText = computed(() => {
  void sessionTick.value
  return String((session.value?.objects || []).filter((o) => !o.readonly && o.kind !== 'raw').length)
})
const saveLabel = computed(() =>
  saveState.value === 'saving' ? '保存中' : saveState.value === 'unsaved' ? '未保存' : '已保存'
)
const saveButtonText = computed(() => {
  if (saveState.value === 'saving') return '保存中...'
  return props.mode === 'vehicle' ? '保存地图' : saveLabel.value
})

const modeHint = computed(() => {
  if (sidePanel.value === 'transform') {
    if (straightenMode.value) {
      return straightenStart.value
        ? '拉线摆正：点击第 2 个点完成对齐（或直接拖拽放开）'
        : '拉线摆正：沿仓库墙面或通道点选/拖出两点，自动拉成水平或垂直'
    }
    return transformCanvasMode.value === 'pan'
      ? '整图变换（浏览画布）：拖动平移视口'
      : '整图变换：框内拖动平移 · 拖黄环旋转 · 拖红/绿箭单轴移动'
  }
  if (pending.value) return `点击画布放置「${label(pending.value)}」`
  if (tool.value === 'link') {
    if (!linkFromUid.value) return '连线模式：点击第 1 个路径点作为起点'
    const fromObj = session.value?.objects.find((o) => o.uid === linkFromUid.value)
    return `起点「${fromObj?.name || '未命名'}」已选，点击第 2 个路径点完成连接/断开`
  }
  if (tool.value === 'box') return '框删模式：拖动矩形区域以清除框内障碍点'
  if (tool.value === 'line') return '画墙模式：从起点拖到终点绘制直线障碍墙'
  return ''
})

function parseInputNum(raw: string): number {
  const trimmed = String(raw ?? '').trim()
  if (!trimmed || trimmed === '-' || trimmed === '+' || trimmed === '.' || trimmed === '-.') return 0
  const n = Number(trimmed)
  return Number.isFinite(n) ? n : 0
}

function formatNumInput(value: number, decimals = 0): string {
  if (!Number.isFinite(value)) return '0'
  const factor = Math.pow(10, decimals)
  const rounded = Math.round(value * factor) / factor
  return Object.is(rounded, -0) || Math.abs(rounded) < 1e-9 ? '0' : String(rounded)
}

function formatMeters(mm: number): string {
  const m = mm / 1000
  const fixed = Math.abs(m) < 0.005 ? 0 : m
  return fixed.toFixed(1)
}

const transformBaseBounds = computed(() => {
  void sessionTick.value
  return session.value?.getContentBounds() || null
})
const transformBaseHull = computed(() => {
  void sessionTick.value
  return session.value?.getContentHull() || []
})
const rotationLocked90 = computed(() => {
  void sessionTick.value
  return !!session.value?.hasZones()
})
const previewTx = computed(() => parseInputNum(tx.value))
const previewTy = computed(() => parseInputNum(ty.value))
const previewYawDeg = computed(() => parseInputNum(yawDeg.value))
const currentTransformPivot = computed<Pt>(() => {
  if (transformPivotMode.value === 'center' && transformBaseBounds.value) {
    return transformBaseBounds.value.center
  }
  return { x: 0, y: 0 }
})
const previewOriginRigid = computed<Rigid>(() =>
  pivotTransformToOriginRigid(
    previewTx.value,
    previewTy.value,
    previewYawDeg.value,
    currentTransformPivot.value
  )
)
const hasTransformPreviewDelta = computed(
  () =>
    Math.abs(previewOriginRigid.value.txMm) >= 1e-4 ||
    Math.abs(previewOriginRigid.value.tyMm) >= 1e-4 ||
    Math.abs(previewOriginRigid.value.yawRad) >= 1e-7
)
const transformAngleInvalid = computed(
  () => rotationLocked90.value && !isQuarterAngleDeg(previewYawDeg.value)
)
const canApplyTransform = computed(
  () => hasTransformPreviewDelta.value && !transformAngleInvalid.value
)
const previewBounds = computed(() => {
  if (!transformBaseHull.value.length) return transformBaseBounds.value
  return computeHullBounds(
    transformBaseHull.value,
    sidePanel.value === 'transform' && hasTransformPreviewDelta.value
      ? previewOriginRigid.value
      : undefined
  )
})
const previewInFirstQuadrant = computed(() => {
  const b = previewBounds.value
  if (!b) return true
  return b.minX >= -0.5 && b.minY >= -0.5
})
const canvasCursor = computed(() => {
  if (sidePanel.value === 'transform') {
    if (straightenMode.value) return 'crosshair'
    if (spacePressed.value || transformCanvasMode.value === 'pan') return 'grab'
    if (transformHoverPart.value === 'rotate') return 'grab'
    if (transformHoverPart.value === 'move-x') return 'ew-resize'
    if (transformHoverPart.value === 'move-y') return 'ns-resize'
    if (transformHoverPart.value === 'move') return 'move'
    return 'grab'
  }
  if (pending.value || tool.value === 'box' || tool.value === 'line') return 'crosshair'
  return 'default'
})

// 动态比例尺计算
const scaleBar = computed(() => {
  const s = Number(scaleText.value) || view.scale
  const targetPx = 90
  const worldMm = targetPx / Math.max(s, 1e-4)
  const steps = [100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000]
  let chosen = steps[steps.length - 1]
  for (const st of steps) {
    if (st >= worldMm) {
      chosen = st
      break
    }
  }
  const px = Math.max(36, Math.min(140, Math.round(chosen * s)))
  const labelText = chosen >= 1000 ? `${chosen / 1000} m` : `${chosen} mm`
  return { px, label: labelText }
})

// 离屏障碍点云缓存（28 万点仅重绘一次，平移缩放 60 FPS）
let obsCanvas: HTMLCanvasElement | null = null
let obsMeta: { minX: number; maxY: number; scale: number; w: number; h: number } | null = null
let obsCacheVersion = -1
let obsCacheTheme = ''
let rafId = 0
let resizeObserver: ResizeObserver | null = null

const pointers = new Map<number, { x: number; y: number }>()
let pinch: { dist: number; mx: number; my: number } | null = null
let longTimer = 0
let downScreen = { x: 0, y: 0 }
let lastScreen = { x: 0, y: 0 }
let drag: {
  kind: string
  start: Pt
  last: Pt
  path: Pt[]
  handle?: string
  moved?: boolean
  startTx?: number
  startTy?: number
  startYawDeg?: number
  pivotWorld?: Pt
  startAngleDeg?: number
  straightenDragged?: boolean
} | null = null
let cursorWorld: Pt | null = null
let lastPick = ''

function label(group: string) {
  return groupLabel(group)
}

function shortLabel(group: string) {
  const full = groupLabel(group)
  return full.length > 3 ? full.slice(0, 3) : full
}

function chooseTool(id: 'pointer' | 'link' | 'eraser' | 'brush' | 'line' | 'box') {
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  tool.value = id
  pending.value = ''
  addPanelOpen.value = false
  if (id !== 'link') linkFromUid.value = ''
  scheduleDraw()
}

function toggleAddPanel() {
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  addPanelOpen.value = !addPanelOpen.value
  if (addPanelOpen.value) {
    tool.value = 'pointer'
    linkFromUid.value = ''
  }
}

function pickPendingGroup(group: string) {
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  pending.value = pending.value === group ? '' : group
  tool.value = 'pointer'
  addPanelOpen.value = false
  scheduleDraw()
}

function toggleSidePanel(panel: 'layers' | 'transform') {
  if (panel === 'transform') {
    openTransform()
    return
  }
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  sidePanel.value = sidePanel.value === panel ? '' : panel
  scheduleDraw()
}

function resetTransformPreview() {
  tx.value = '0'
  ty.value = '0'
  yawDeg.value = '0'
  straightenMode.value = false
  straightenStart.value = null
  transformHoverPart.value = ''
  scheduleDraw()
}

function closeTransformPanel(silent = false) {
  const hadDelta = sidePanel.value === 'transform' && hasTransformPreviewDelta.value
  sidePanel.value = ''
  tx.value = '0'
  ty.value = '0'
  yawDeg.value = '0'
  straightenMode.value = false
  straightenStart.value = null
  transformCanvasMode.value = 'move'
  transformHoverPart.value = ''
  if (hadDelta && !silent) {
    message.value = '已取消未应用的变换预览'
  }
  scheduleDraw()
}

function openTransform() {
  if (sidePanel.value === 'transform') {
    closeTransformPanel()
    return
  }
  tool.value = 'pointer'
  pending.value = ''
  addPanelOpen.value = false
  selectedId.value = ''
  linkFromUid.value = ''
  sidePanel.value = 'transform'
  tx.value = '0'
  ty.value = '0'
  yawDeg.value = '0'
  transformCanvasMode.value = 'move'
  straightenMode.value = false
  straightenStart.value = null
  transformHoverPart.value = ''
  scheduleDraw()
}

function setTransformPivotMode(mode: 'center' | 'origin') {
  if (transformPivotMode.value === mode) return
  const curRigid = previewOriginRigid.value
  transformPivotMode.value = mode
  const nextPivot =
    mode === 'center' && transformBaseBounds.value ? transformBaseBounds.value.center : { x: 0, y: 0 }
  const converted = originRigidToPivotTransform(curRigid, nextPivot)
  tx.value = formatNumInput(converted.txMm, 0)
  ty.value = formatNumInput(converted.tyMm, 0)
  yawDeg.value = formatNumInput(converted.yawDeg, 2)
  scheduleDraw()
}

function nudgeTransformAxis(axis: 'x' | 'y', deltaMm: number) {
  if (axis === 'x') {
    tx.value = formatNumInput(previewTx.value + deltaMm, 0)
  } else {
    ty.value = formatNumInput(previewTy.value + deltaMm, 0)
  }
  scheduleDraw()
}

function nudgeTransformYaw(deltaDeg: number) {
  let next = normalizeAngleDeg(previewYawDeg.value + deltaDeg)
  if (rotationLocked90.value) {
    next = normalizeAngleDeg(Math.round(next / 90) * 90)
  }
  yawDeg.value = formatNumInput(next, 2)
  scheduleDraw()
}

function onYawSliderInput(ev: Event) {
  let val = Number((ev.target as HTMLInputElement).value)
  if (!Number.isFinite(val)) return
  if (rotationLocked90.value) {
    val = normalizeAngleDeg(Math.round(val / 90) * 90)
  }
  yawDeg.value = formatNumInput(val, 2)
  scheduleDraw()
}

function toggleStraightenMode() {
  if (rotationLocked90.value) {
    message.value = '存在定位区或安全区时仅支持 90° 倍数旋转'
    return
  }
  straightenMode.value = !straightenMode.value
  straightenStart.value = null
  if (straightenMode.value) {
    transformCanvasMode.value = 'move'
  }
  scheduleDraw()
}

function snapPreviewToFirstQuadrant() {
  const hull = transformBaseHull.value
  if (!hull.length) {
    message.value = '没有可对齐的地图内容'
    return
  }
  const rotOnlyRigid = pivotTransformToOriginRigid(
    0,
    0,
    previewYawDeg.value,
    currentTransformPivot.value
  )
  const b0 = computeHullBounds(hull, rotOnlyRigid)
  if (!b0) return
  const nextTx = Math.round(DEFAULT_FIRST_QUADRANT_MARGIN_MM - b0.minX)
  const nextTy = Math.round(DEFAULT_FIRST_QUADRANT_MARGIN_MM - b0.minY)
  tx.value = formatNumInput(nextTx, 0)
  ty.value = formatNumInput(nextTy, 0)
  message.value = '已将预览贴齐第一象限（留 1m 边距），点击「应用变换」生效'
  scheduleDraw()
}

function collapse() {
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  toolbarOpen.value = false
  tool.value = 'pointer'
  addPanelOpen.value = false
  pending.value = ''
  linkFromUid.value = ''
  scheduleDraw()
}

function toggleLayer(group: string, ev: Event) {
  layers[group] = (ev.target as HTMLInputElement).checked
  scheduleDraw()
}

function setLayers(visibleFlag: boolean) {
  for (const group of addGroups) layers[group] = visibleFlag
  showSafetyAreas.value = visibleFlag
  scheduleDraw()
}

function snapDiameter() {
  const step = stepMm.value
  diameter.value = Math.min(2000, Math.max(step, Math.round(diameter.value / step) * step))
}

function bumpTick() {
  sessionTick.value += 1
  if (session.value) {
    saveState.value = session.value.dirty ? 'unsaved' : 'saved'
  }
}

function run(action: () => boolean | void | undefined) {
  action()
  bumpTick()
  syncDraft()
  scheduleDraw()
}

function visible(object: Sem) {
  if (object.kind === 'safety-area') return showSafetyAreas.value
  if (object.kind === 'raw') return false
  return layers[object.group] !== false
}

function worldFromClient(clientX: number, clientY: number): Pt {
  const rect = canvas.value!.getBoundingClientRect()
  const sx = clientX - rect.left
  const sy = clientY - rect.top
  return {
    x: (sx - rect.width / 2) / view.scale + view.cx,
    y: (rect.height / 2 - sy) / view.scale + view.cy
  }
}

function screenFromWorld(x: number, y: number, width: number, height: number): [number, number] {
  return [width / 2 + (x - view.cx) * view.scale, height / 2 - (y - view.cy) * view.scale]
}

function pinchState() {
  const pts = [...pointers.values()]
  const dx = pts[0].x - pts[1].x
  const dy = pts[0].y - pts[1].y
  return {
    dist: Math.max(1, Math.hypot(dx, dy)),
    mx: (pts[0].x + pts[1].x) / 2,
    my: (pts[0].y + pts[1].y) / 2
  }
}

function abortGesture() {
  if (drag && (drag.kind === 'move' || drag.kind === 'handle' || drag.kind === 'yaw')) {
    session.value?.endObjectDrag()
  }
  drag = null
  window.clearTimeout(longTimer)
}

function zoomBy(factor: number, focusClientX?: number, focusClientY?: number) {
  const prevScale = view.scale
  const nextScale = Math.max(0.005, Math.min(5, prevScale * factor))
  if (canvas.value && focusClientX !== undefined && focusClientY !== undefined) {
    const rect = canvas.value.getBoundingClientRect()
    const sx = focusClientX - rect.left
    const sy = focusClientY - rect.top
    const wx = (sx - rect.width / 2) / prevScale + view.cx
    const wy = (rect.height / 2 - sy) / prevScale + view.cy
    view.scale = nextScale
    view.cx = wx - (sx - rect.width / 2) / nextScale
    view.cy = wy - (rect.height / 2 - sy) / nextScale
  } else {
    view.scale = nextScale
  }
  scaleText.value = view.scale.toFixed(4)
  scheduleDraw()
}

function centerOnRobot() {
  if (!robotOnline.value) return
  view.cx = robot.pose[0]
  view.cy = robot.pose[1]
  scheduleDraw()
}

function yawHandleWorld(object: Sem): Pt | null {
  if (
    !object.position ||
    object.readonly ||
    object.kind === 'reflector' ||
    object.kind === 'pole'
  ) {
    return null
  }
  const rad = ((object.yaw || 0) * Math.PI) / 180
  const lenWorld = 46 / view.scale
  return {
    x: object.position.x + Math.cos(rad) * lenWorld,
    y: object.position.y + Math.sin(rad) * lenWorld
  }
}

function hitHandle(world: Pt): string {
  const obj = selected.value
  if (!obj || obj.readonly) return ''
  const tol = (touchUi.value ? 22 : 14) / view.scale

  if (obj.kind === 'feature-line' && obj.start && obj.end) {
    if (Math.hypot(world.x - obj.start.x, world.y - obj.start.y) <= tol) return 'start'
    if (Math.hypot(world.x - obj.end.x, world.y - obj.end.y) <= tol) return 'end'
  }
  if (obj.kind === 'zone' && obj.min && obj.max) {
    const corners: [string, Pt][] = [
      ['nw', { x: obj.min.x, y: obj.max.y }],
      ['ne', { x: obj.max.x, y: obj.max.y }],
      ['sw', { x: obj.min.x, y: obj.min.y }],
      ['se', { x: obj.max.x, y: obj.min.y }]
    ]
    for (const [id, pt] of corners) {
      if (Math.hypot(world.x - pt.x, world.y - pt.y) <= tol) return id
    }
  }
  const yh = yawHandleWorld(obj)
  if (yh && Math.hypot(world.x - yh.x, world.y - yh.y) <= tol) return 'yaw'
  return ''
}

function distToSeg2DScreen(p: Pt, a: Pt, b: Pt): number {
  const dx = b.x - a.x
  const dy = b.y - a.y
  const len2 = dx * dx + dy * dy
  if (len2 < 1e-6) return Math.hypot(p.x - a.x, p.y - a.y)
  const t = Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2))
  return Math.hypot(p.x - (a.x + dx * t), p.y - (a.y + dy * t))
}

function pointInConvexQuad(p: Pt, quad: [Pt, Pt, Pt, Pt]): boolean {
  let sign = 0
  for (let i = 0; i < 4; i += 1) {
    const a = quad[i]
    const b = quad[(i + 1) % 4]
    const c = (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x)
    if (Math.abs(c) < 1e-6) continue
    const s = c > 0 ? 1 : -1
    if (sign === 0) sign = s
    else if (sign !== s) return false
  }
  return true
}

function getTransformGizmoScreen(width: number, height: number) {
  const b = transformBaseBounds.value
  if (!b) return null
  const rigid = previewOriginRigid.value
  const nw = applyRigidPoint({ x: b.minX, y: b.maxY }, rigid)
  const ne = applyRigidPoint({ x: b.maxX, y: b.maxY }, rigid)
  const se = applyRigidPoint({ x: b.maxX, y: b.minY }, rigid)
  const sw = applyRigidPoint({ x: b.minX, y: b.minY }, rigid)
  const [nwx, nwy] = screenFromWorld(nw.x, nw.y, width, height)
  const [nex, ney] = screenFromWorld(ne.x, ne.y, width, height)
  const [sex, sey] = screenFromWorld(se.x, se.y, width, height)
  const [swx, swy] = screenFromWorld(sw.x, sw.y, width, height)
  const quad: [Pt, Pt, Pt, Pt] = [
    { x: nwx, y: nwy },
    { x: nex, y: ney },
    { x: sex, y: sey },
    { x: swx, y: swy }
  ]
  const pivotOrig = currentTransformPivot.value
  const pivotWorld: Pt = { x: pivotOrig.x + previewTx.value, y: pivotOrig.y + previewTy.value }
  const [px, py] = screenFromWorld(pivotWorld.x, pivotWorld.y, width, height)
  const pivot: Pt = { x: px, y: py }
  const axisLen = touchUi.value ? 52 : 46
  const xHandle: Pt = { x: px + axisLen, y: py }
  const yHandle: Pt = { x: px, y: py - axisLen }

  // RViz 风格居中旋转圆环：始终位于支点周围，不会在适配整图后被顶部提示栏遮挡
  const rotRingR = touchUi.value ? 74 : 66
  const knobAngle = Math.PI / 4 + rigid.yawRad
  const rotHandle: Pt = {
    x: px + Math.cos(knobAngle) * rotRingR,
    y: py - Math.sin(knobAngle) * rotRingR
  }

  const boxCenterWorld = applyRigidPoint(b.center, rigid)
  const [bcx, bcy] = screenFromWorld(boxCenterWorld.x, boxCenterWorld.y, width, height)

  return {
    quad,
    rotRingR,
    rotHandle,
    pivot,
    pivotWorld,
    xHandle,
    yHandle,
    boxCenter: { x: bcx, y: bcy }
  }
}

function hitTransformGizmo(sx: number, sy: number): '' | 'rotate' | 'move-x' | 'move-y' | 'move' {
  const el = canvas.value
  if (!el) return ''
  const g = getTransformGizmoScreen(el.clientWidth, el.clientHeight)
  if (!g) return ''
  const pt: Pt = { x: sx, y: sy }
  const tol = touchUi.value ? 24 : 16
  const ringTol = touchUi.value ? 14 : 10
  if (Math.hypot(pt.x - g.rotHandle.x, pt.y - g.rotHandle.y) <= tol) return 'rotate'
  const distPivot = Math.hypot(pt.x - g.pivot.x, pt.y - g.pivot.y)
  if (Math.abs(distPivot - g.rotRingR) <= ringTol) return 'rotate'
  if (distPivot > 12 && distPivot < g.rotRingR - ringTol) {
    if (distToSeg2DScreen(pt, g.pivot, g.xHandle) <= (touchUi.value ? 15 : 10)) return 'move-x'
    if (distToSeg2DScreen(pt, g.pivot, g.yHandle) <= (touchUi.value ? 15 : 10)) return 'move-y'
  }
  if (distPivot <= tol) return 'move'
  if (pointInConvexQuad(pt, g.quad)) return 'move'
  if (Math.hypot(pt.x - g.boxCenter.x, pt.y - g.boxCenter.y) <= 44) return 'move'
  return ''
}

function applyStraightenLine(a: Pt, b: Pt) {
  const el = canvas.value
  if (!el) return
  const [ax, ay] = screenFromWorld(a.x, a.y, el.clientWidth, el.clientHeight)
  const [bx, by] = screenFromWorld(b.x, b.y, el.clientWidth, el.clientHeight)
  if (Math.hypot(bx - ax, by - ay) < 12) {
    message.value = '两点距离过近，请沿墙面拉出更长的参考线'
    return
  }
  const delta = computeLineStraightenDeltaDeg(a, b)
  const nextYaw = normalizeAngleDeg(previewYawDeg.value + delta)
  yawDeg.value = formatNumInput(nextYaw, 2)
  straightenMode.value = false
  straightenStart.value = null
  const sign = delta >= 0 ? '+' : ''
  message.value = `已按参考线调整旋转 ${sign}${delta.toFixed(2)}°（点击「应用变换」生效）`
  scheduleDraw()
}

function onDown(ev: PointerEvent) {
  canvas.value?.setPointerCapture?.(ev.pointerId)
  pointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY })
  if (pointers.size >= 2) {
    abortGesture()
    pinch = pinchState()
    return
  }

  const world = worldFromClient(ev.clientX, ev.clientY)
  cursorWorld = world
  downScreen = { x: ev.clientX, y: ev.clientY }
  lastScreen = { x: ev.clientX, y: ev.clientY }
  const pickTol = (touchUi.value ? 22 : 14) / view.scale

  // 整图变换交互模式（独立接管画布，避免误选/误改点位）
  if (sidePanel.value === 'transform') {
    const rect = canvas.value!.getBoundingClientRect()
    const sx = ev.clientX - rect.left
    const sy = ev.clientY - rect.top

    // 中键 / 右键 / 空格键：强制平移视口
    if (ev.button === 1 || ev.button === 2 || spacePressed.value) {
      drag = { kind: 'pan', start: world, last: world, path: [world] }
      scheduleDraw()
      return
    }

    // 两点拉平模式：支持“点一下再点一下”或“按下拖出一条线”
    if (straightenMode.value) {
      if (!straightenStart.value) {
        straightenStart.value = world
        drag = { kind: 'xform-straighten', start: world, last: world, path: [world], straightenDragged: false }
      } else {
        applyStraightenLine(straightenStart.value, world)
        drag = null
      }
      scheduleDraw()
      return
    }

    if (transformCanvasMode.value === 'pan') {
      drag = { kind: 'pan', start: world, last: world, path: [world] }
      scheduleDraw()
      return
    }

    const hit = hitTransformGizmo(sx, sy)
    if (hit === 'rotate') {
      const g = getTransformGizmoScreen(rect.width, rect.height)
      const pw = g?.pivotWorld || { x: currentTransformPivot.value.x + previewTx.value, y: currentTransformPivot.value.y + previewTy.value }
      const startAngleDeg = (Math.atan2(world.y - pw.y, world.x - pw.x) * 180) / Math.PI
      drag = {
        kind: 'xform-rotate',
        start: world,
        last: world,
        path: [world],
        startYawDeg: previewYawDeg.value,
        pivotWorld: pw,
        startAngleDeg
      }
    } else if (hit === 'move' || hit === 'move-x' || hit === 'move-y') {
      drag = {
        kind: hit === 'move-x' ? 'xform-move-x' : hit === 'move-y' ? 'xform-move-y' : 'xform-move',
        start: world,
        last: world,
        path: [world],
        startTx: previewTx.value,
        startTy: previewTy.value
      }
    } else {
      drag = { kind: 'pan', start: world, last: world, path: [world] }
    }
    scheduleDraw()
    return
  }

  // 连线工具：双击两个 PathPoint 直接连接或断开
  if (tool.value === 'link') {
    const hit = session.value?.pickPathPoint(world, pickTol)
    if (!hit) {
      // 空白处可平滑平移地图
      drag = { kind: 'pan', start: world, last: world, path: [world] }
      return
    }
    if (!linkFromUid.value) {
      linkFromUid.value = hit.uid
      selectedId.value = hit.uid
      syncDraft()
      scheduleDraw()
      return
    }
    if (linkFromUid.value === hit.uid) {
      linkFromUid.value = ''
      scheduleDraw()
      return
    }
    const res = session.value?.togglePathConnection(linkFromUid.value, hit.uid, {
      bidirectional: linkBidirectional.value,
      postureDir: linkPosture.value
    })
    if (res) {
      message.value = res.message
      if (res.ok) {
        bumpTick()
        selectedId.value = hit.uid
        linkFromUid.value = hit.uid
        syncDraft()
      }
    }
    scheduleDraw()
    return
  }

  drag = { kind: tool.value, start: world, last: world, path: [world] }

  if (touchUi.value && tool.value === 'pointer') {
    window.clearTimeout(longTimer)
    longTimer = window.setTimeout(() => {
      const found = session.value?.pick(world, pickTol, undefined, visible)
      hoverText.value = found ? `${label(found.group)} ${found.name}` : ''
      const rect = canvas.value!.getBoundingClientRect()
      hoverAt.x = ev.clientX - rect.left
      hoverAt.y = ev.clientY - rect.top
    }, 450)
  }

  if (tool.value === 'pointer') {
    if (pending.value) {
      const uid = session.value?.addObject(pending.value, world) || ''
      selectedId.value = uid
      pending.value = ''
      sidePanel.value = ''
      bumpTick()
      syncDraft()
      scheduleDraw()
      return
    }

    const handle = hitHandle(world)
    const found = session.value?.pick(world, pickTol, lastPick, visible)
    if (handle === 'yaw') {
      drag.kind = 'yaw'
      session.value?.beginObjectDrag()
      scheduleDraw()
      return
    }
    if (handle && (!found || found.uid === selectedId.value)) {
      drag.kind = 'handle'
      drag.handle = handle
      session.value?.beginObjectDrag()
      scheduleDraw()
      return
    }
    lastPick = found?.uid || ''
    selectedId.value = found?.uid || ''
    if (found) {
      sidePanel.value = ''
      drag.kind = 'move'
      session.value?.beginObjectDrag()
    } else {
      drag.kind = 'pan'
    }
    syncDraft()
  }

  scheduleDraw()
}

function onMove(ev: PointerEvent) {
  if (pointers.has(ev.pointerId)) {
    pointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY })
  }

  // 修复双指焦点缩放与双指平移
  if (pointers.size >= 2 && pinch && canvas.value) {
    const next = pinchState()
    const rect = canvas.value.getBoundingClientRect()
    const prevScale = view.scale
    const nextScale = Math.max(0.005, Math.min(5, prevScale * (next.dist / pinch.dist)))
    const prevSx = pinch.mx - rect.left
    const prevSy = pinch.my - rect.top
    const wx = (prevSx - rect.width / 2) / prevScale + view.cx
    const wy = (rect.height / 2 - prevSy) / prevScale + view.cy
    const nextSx = next.mx - rect.left
    const nextSy = next.my - rect.top
    view.scale = nextScale
    view.cx = wx - (nextSx - rect.width / 2) / nextScale
    view.cy = wy - (rect.height / 2 - nextSy) / nextScale
    scaleText.value = view.scale.toFixed(4)
    pinch = next
    scheduleDraw()
    return
  }

  if (Math.hypot(ev.clientX - downScreen.x, ev.clientY - downScreen.y) > 8) {
    window.clearTimeout(longTimer)
  }

  const world = worldFromClient(ev.clientX, ev.clientY)
  cursorWorld = world
  const rect = canvas.value!.getBoundingClientRect()
  hoverAt.x = ev.clientX - rect.left
  hoverAt.y = ev.clientY - rect.top

  if (sidePanel.value === 'transform' && !drag) {
    hoverText.value = ''
    if (!straightenMode.value && transformCanvasMode.value === 'move' && !spacePressed.value) {
      const nextPart = hitTransformGizmo(ev.clientX - rect.left, ev.clientY - rect.top)
      if (nextPart !== transformHoverPart.value) {
        transformHoverPart.value = nextPart
        scheduleDraw()
      }
    } else if (transformHoverPart.value) {
      transformHoverPart.value = ''
      scheduleDraw()
    }
    if (straightenMode.value && straightenStart.value) {
      scheduleDraw()
    }
    return
  }

  if (tool.value === 'pointer' && !drag) {
    const found = session.value?.pick(world, 14 / view.scale, undefined, visible)
    hoverText.value = found ? `${label(found.group)} ${found.name}` : ''
  } else {
    hoverText.value = ''
  }

  if (!drag || !session.value) {
    if (isStrokeTool.value) scheduleDraw()
    return
  }

  // 修复：使用 clientX/clientY 增量替代在触屏下失效的 ev.movementX/Y
  const dxScreen = ev.clientX - lastScreen.x
  const dyScreen = ev.clientY - lastScreen.y
  lastScreen = { x: ev.clientX, y: ev.clientY }

  const totalDragPx = Math.hypot(ev.clientX - downScreen.x, ev.clientY - downScreen.y)
  if ((drag.kind === 'move' || drag.kind === 'handle' || drag.kind === 'yaw') && !drag.moved) {
    // 10 寸触屏 8px 拖拽启动死区：单击选中绝不误拖点位
    if (totalDragPx < 8) {
      return
    }
    drag.moved = true
    drag.last = world
  }

  if (drag.kind === 'xform-straighten') {
    if (totalDragPx >= 12) drag.straightenDragged = true
    drag.last = world
    scheduleDraw()
    return
  }

  if (drag.kind === 'xform-move' || drag.kind === 'xform-move-x' || drag.kind === 'xform-move-y') {
    let dxWorld = (ev.clientX - downScreen.x) / view.scale
    let dyWorld = -(ev.clientY - downScreen.y) / view.scale
    if (drag.kind === 'xform-move-x') {
      dyWorld = 0
    } else if (drag.kind === 'xform-move-y') {
      dxWorld = 0
    } else if (ev.shiftKey) {
      if (Math.abs(dxWorld) >= Math.abs(dyWorld)) dyWorld = 0
      else dxWorld = 0
    }
    tx.value = formatNumInput((drag.startTx || 0) + dxWorld, 0)
    ty.value = formatNumInput((drag.startTy || 0) + dyWorld, 0)
    drag.last = world
    scheduleDraw()
    return
  }

  if (drag.kind === 'xform-rotate' && drag.pivotWorld) {
    const curAngle =
      (Math.atan2(world.y - drag.pivotWorld.y, world.x - drag.pivotWorld.x) * 180) / Math.PI
    const rawDelta = normalizeAngleDeg(curAngle - (drag.startAngleDeg || 0))
    let nextYaw = normalizeAngleDeg((drag.startYawDeg || 0) + rawDelta)
    if (rotationLocked90.value) {
      nextYaw = normalizeAngleDeg(Math.round(nextYaw / 90) * 90)
    } else if (ev.shiftKey) {
      nextYaw = normalizeAngleDeg(Math.round(nextYaw / 15) * 15)
    } else {
      const snap90 = Math.round(nextYaw / 90) * 90
      if (Math.abs(nextYaw - snap90) <= 2.5) {
        nextYaw = normalizeAngleDeg(snap90)
      }
      nextYaw = Math.round(nextYaw * 10) / 10
    }
    yawDeg.value = formatNumInput(nextYaw, 1)
    drag.last = world
    scheduleDraw()
    return
  }

  if (drag.kind === 'pan' || drag.kind === 'pointer') {
    view.cx -= dxScreen / view.scale
    view.cy += dyScreen / view.scale
  } else if (drag.kind === 'yaw' && selected.value?.position) {
    let deg =
      (Math.atan2(world.y - selected.value.position.y, world.x - selected.value.position.x) * 180) /
      Math.PI
    // 贴近 90°/45° 整数倍时轻吸附（±4°）
    const snapped45 = Math.round(deg / 45) * 45
    if (Math.abs(deg - snapped45) <= 4) deg = snapped45
    selected.value.yaw = Math.round(deg * 10) / 10
    draft.yaw = String(selected.value.yaw)
  } else if (drag.kind === 'move' && selected.value) {
    // 使用屏幕增量换算世界偏移，即便容器尺寸变化也不会产生坐标系跳变
    moveObject(selected.value, dxScreen / view.scale, -dyScreen / view.scale)
    syncDraft()
  } else if (drag.kind === 'handle' && selected.value) {
    resizeObject(selected.value, drag.handle || '', world)
    syncDraft()
  } else if (drag.kind === 'brush' || drag.kind === 'eraser') {
    const prev = drag.path[drag.path.length - 1]
    if (!prev || Math.hypot(world.x - prev.x, world.y - prev.y) >= stepMm.value * 0.5) {
      drag.path.push(world)
    }
  }
  drag.last = world
  scheduleDraw()
}

function onUp(ev: PointerEvent) {
  pointers.delete(ev.pointerId)
  if (pointers.size < 2) pinch = null
  window.clearTimeout(longTimer)
  if (!drag || !session.value) return

  const current = drag
  drag = null

  if (current.kind === 'xform-straighten') {
    if (current.straightenDragged && straightenStart.value) {
      applyStraightenLine(straightenStart.value, current.last)
    }
    scheduleDraw()
    return
  }
  if (
    current.kind === 'xform-move' ||
    current.kind === 'xform-move-x' ||
    current.kind === 'xform-move-y' ||
    current.kind === 'xform-rotate'
  ) {
    scheduleDraw()
    return
  }

  if (current.kind === 'box') {
    if (session.value.deleteInRect(current.start, current.last)) bumpTick()
  } else if (current.kind === 'eraser') {
    const res = session.value.erase(current.path, diameter.value / 2)
    if (res.message) message.value = res.message
    if (res.ok) bumpTick()
  } else if (current.kind === 'brush') {
    const res = session.value.paint(current.path, diameter.value / 2, 'paint')
    if (res.message) message.value = res.message
    if (res.ok) bumpTick()
  } else if (current.kind === 'line') {
    const res = session.value.paint([current.start, current.last], diameter.value / 2, 'line')
    if (res.message) message.value = res.message
    if (res.ok) bumpTick()
  } else if (current.kind === 'move' || current.kind === 'handle' || current.kind === 'yaw') {
    if (session.value.endObjectDrag()) bumpTick()
  }
  scheduleDraw()
}

function onWheel(ev: WheelEvent) {
  zoomBy(ev.deltaY < 0 ? 1.15 : 1 / 1.15, ev.clientX, ev.clientY)
}

function onKey(ev: KeyboardEvent) {
  if ((ev.target as HTMLElement)?.tagName === 'INPUT') return
  if (ev.code === 'Space' && sidePanel.value === 'transform') {
    ev.preventDefault()
    spacePressed.value = true
    return
  }
  if (sidePanel.value === 'transform') {
    if (ev.key === 'Escape') {
      ev.preventDefault()
      if (straightenMode.value) {
        straightenMode.value = false
        straightenStart.value = null
        scheduleDraw()
      } else {
        closeTransformPanel()
      }
      return
    }
    if (ev.key === 'Enter' && canApplyTransform.value) {
      ev.preventDefault()
      applyTransform()
      return
    }
    const step = ev.shiftKey ? 500 : 50
    if (ev.key === 'ArrowLeft') {
      ev.preventDefault()
      nudgeTransformAxis('x', -step)
      return
    }
    if (ev.key === 'ArrowRight') {
      ev.preventDefault()
      nudgeTransformAxis('x', step)
      return
    }
    if (ev.key === 'ArrowUp') {
      ev.preventDefault()
      nudgeTransformAxis('y', step)
      return
    }
    if (ev.key === 'ArrowDown') {
      ev.preventDefault()
      nudgeTransformAxis('y', -step)
      return
    }
    if (ev.key === '[' || ev.key === ']') {
      ev.preventDefault()
      const dir = ev.key === '[' ? 1 : -1
      const degStep = rotationLocked90.value ? 90 : ev.shiftKey ? 5 : 0.5
      nudgeTransformYaw(dir * degStep)
      return
    }
  }
  if (ev.key === 'Delete' || ev.key === 'Backspace') removeSelected()
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'z') {
    ev.preventDefault()
    run(() => (ev.shiftKey ? session.value?.redo() : session.value?.undo()))
  }
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 's') {
    ev.preventDefault()
    void save(false)
  }
}

function onWindowKeyUp(ev: KeyboardEvent) {
  if (ev.code === 'Space') {
    spacePressed.value = false
  }
}

function moveObject(object: Sem, dx: number, dy: number) {
  if (object.position) {
    object.position = { x: object.position.x + dx, y: object.position.y + dy }
  }
  if (object.start && object.end) {
    object.start = { x: object.start.x + dx, y: object.start.y + dy }
    object.end = { x: object.end.x + dx, y: object.end.y + dy }
  }
  if (object.min && object.max) {
    object.min = { x: object.min.x + dx, y: object.min.y + dy }
    object.max = { x: object.max.x + dx, y: object.max.y + dy }
  }
}

function resizeObject(object: Sem, handle: string, world: Pt) {
  if (object.kind === 'feature-line' && object.start && object.end) {
    if (handle === 'start') object.start = { ...world }
    else object.end = { ...world }
    return
  }
  if (object.kind === 'zone' && object.min && object.max) {
    const x1 = handle.includes('w') ? world.x : object.min.x
    const x2 = handle.includes('e') ? world.x : object.max.x
    const y1 = handle.includes('s') ? world.y : object.min.y
    const y2 = handle.includes('n') ? world.y : object.max.y
    object.min = { x: Math.min(x1, x2), y: Math.min(y1, y2) }
    object.max = { x: Math.max(x1, x2), y: Math.max(y1, y2) }
  }
}

function syncDraft() {
  const object = selected.value
  if (!object) return
  draft.name = object.name
  const pos = object.position || object.start || object.min || { x: 0, y: 0 }
  draft.x = String(Math.round(pos.x))
  draft.y = String(Math.round(pos.y))
  draft.yaw = String(Math.round((object.yaw || 0) * 100) / 100)
  draft.x2 = object.max ? String(Math.round(object.max.x)) : ''
  draft.y2 = object.max ? String(Math.round(object.max.y)) : ''
  draft.pass = !!object.allowPassingThrough
  draft.liftWarehouse = !!object.liftWarehouse
  draft.connections = (object.connections || []).map((conn) => {
    const rawPosture = conn.posture || ''
    const suffix = rawPosture.includes(':') ? rawPosture.split(':').pop() : ''
    const dir: 'F' | 'B' | 'O' = suffix === 'B' ? 'B' : suffix === 'O' ? 'O' : 'F'
    return {
      name: conn.name,
      cost: conn.cost === undefined ? '' : String(conn.cost),
      posture: rawPosture,
      postureDir: dir,
      type: conn.type === undefined ? '0' : String(conn.type),
      x1: conn.x1 === undefined ? '' : String(conn.x1),
      y1: conn.y1 === undefined ? '' : String(conn.y1),
      x2: conn.x2 === undefined ? '' : String(conn.x2),
      y2: conn.y2 === undefined ? '' : String(conn.y2),
      extra: conn.extra
    }
  })
}

function setQuickYaw(deg: number) {
  draft.yaw = String(deg)
  applyProps()
}

function nudgeYaw(delta: number) {
  let next = (Number(draft.yaw) || 0) + delta
  while (next > 180) next -= 360
  while (next <= -180) next += 360
  draft.yaw = String(Math.round(next * 10) / 10)
  applyProps()
}

function startVisualLinkFromSelected() {
  if (!selected.value || selected.value.kind !== 'path') return
  tool.value = 'link'
  linkFromUid.value = selected.value.uid
  scheduleDraw()
}

function applyProps() {
  const object = selected.value
  if (!object || !session.value || object.readonly) return
  const x = Number(draft.x)
  const y = Number(draft.y)
  const yaw = Number(draft.yaw)
  if (!Number.isFinite(x) || !Number.isFinite(y)) return
  const patch: Partial<Sem> = { name: draft.name.trim() }

  if (object.kind === 'feature-line' && object.start && object.end) {
    patch.start = { x, y }
    patch.end = { x: object.end.x + (x - object.start.x), y: object.end.y + (y - object.start.y) }
  } else if (object.kind === 'zone') {
    const x2 = Number(draft.x2)
    const y2 = Number(draft.y2)
    if (!Number.isFinite(x2) || !Number.isFinite(y2)) return
    patch.min = { x: Math.min(x, x2), y: Math.min(y, y2) }
    patch.max = { x: Math.max(x, x2), y: Math.max(y, y2) }
  } else {
    patch.position = { x, y }
    if (object.kind !== 'reflector' && object.kind !== 'pole' && Number.isFinite(yaw)) {
      patch.yaw = yaw
    }
    if (object.kind === 'goal') patch.allowPassingThrough = draft.pass
    if (object.kind === 'path') {
      patch.liftWarehouse = draft.liftWarehouse
      patch.connections = draft.connections
        .filter((item) => item.name.trim())
        .map((item) => {
          const targetName = item.name.trim()
          const rawPosture = item.posture.trim()
          const posture =
            rawPosture && rawPosture.endsWith(`:${item.postureDir}`)
              ? rawPosture
              : rawPosture && rawPosture.includes(':')
                ? `${rawPosture.slice(0, rawPosture.lastIndexOf(':') + 1)}${item.postureDir}`
                : `::${item.postureDir}`
          const typeNum = item.type !== '' ? Number(item.type) : 0
          return {
            name: targetName,
            ...(item.cost !== '' ? { cost: Number(item.cost) } : {}),
            posture,
            type: Number.isFinite(typeNum) ? typeNum : 0,
            ...(typeNum === 1 || item.x1 !== '' ? { x1: Number(item.x1) || 0 } : {}),
            ...(typeNum === 1 || item.y1 !== '' ? { y1: Number(item.y1) || 0 } : {}),
            ...(typeNum === 1 || item.x2 !== '' ? { x2: Number(item.x2) || 0 } : {}),
            ...(typeNum === 1 || item.y2 !== '' ? { y2: Number(item.y2) || 0 } : {}),
            ...(item.extra ? { extra: item.extra } : {})
          }
        })
    }
  }
  const updateRes = session.value.updateObject(object.uid, patch)
  if (!updateRes.ok) {
    if (updateRes.message) message.value = updateRes.message
    return
  }
  bumpTick()
  syncDraft()
  scheduleDraw()
}

function locate() {
  if (!selected.value) return
  const center = objectCenter(selected.value)
  view.cx = center.x
  view.cy = center.y
  scheduleDraw()
}

function removeSelected() {
  if (!selectedId.value || !session.value) return
  if (selected.value?.readonly) return
  session.value.removeObject(selectedId.value)
  if (linkFromUid.value === selectedId.value) linkFromUid.value = ''
  selectedId.value = ''
  bumpTick()
  scheduleDraw()
}

function isMapMostlyInView(): boolean {
  const el = canvas.value
  const b = session.value?.getContentBounds()
  if (!el || !b) return true
  const halfW = (el.clientWidth || 800) / 2 / view.scale
  const halfH = (el.clientHeight || 600) / 2 / view.scale
  const vMinX = view.cx - halfW
  const vMaxX = view.cx + halfW
  const vMinY = view.cy - halfH
  const vMaxY = view.cy + halfH
  const ix = Math.max(0, Math.min(b.maxX, vMaxX) - Math.max(b.minX, vMinX))
  const iy = Math.max(0, Math.min(b.maxY, vMaxY) - Math.max(b.minY, vMinY))
  if (ix <= 0 || iy <= 0) return false
  const mapW = Math.max(1, b.maxX - b.minX)
  const mapH = Math.max(1, b.maxY - b.minY)
  const viewW = Math.max(1, vMaxX - vMinX)
  const viewH = Math.max(1, vMaxY - vMinY)
  const coverMap = (ix / mapW) * (iy / mapH)
  const coverView = (ix / viewW) * (iy / viewH)
  return coverMap >= 0.2 || coverView >= 0.2
}

function applyTransform() {
  if (!session.value) return
  if (transformAngleInvalid.value) {
    message.value = '有功能区或安全区时整图旋转只能是 90° 的整数倍'
    return
  }
  const res = session.value.transformAround(
    previewTx.value,
    previewTy.value,
    previewYawDeg.value,
    currentTransformPivot.value
  )
  if (!res.ok) {
    message.value = res.message
    return
  }
  message.value = ''
  sidePanel.value = ''
  tx.value = '0'
  ty.value = '0'
  yawDeg.value = '0'
  straightenMode.value = false
  straightenStart.value = null
  transformCanvasMode.value = 'move'
  transformHoverPart.value = ''
  bumpTick()
  if (isMapMostlyInView()) {
    scheduleDraw()
  } else {
    fit()
  }
}

function onAlign() {
  if (!session.value) return
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  const res = session.value.align()
  if (!res.ok) {
    message.value = res.message
    return
  }
  if (res.changed === false) {
    message.value = res.message || '当前地图已在第一象限，无需调整'
    fit()
    return
  }
  const parts: string[] = []
  if (res.yawDeg && Math.abs(res.yawDeg) >= 0.05) {
    const sign = res.yawDeg > 0 ? '+' : ''
    parts.push(`旋转 ${sign}${res.yawDeg.toFixed(1)}°`)
  }
  const dx = res.txMm || 0
  const dy = res.tyMm || 0
  if (Math.abs(dx) >= 1 || Math.abs(dy) >= 1) {
    const fx = `${dx >= 0 ? '+' : ''}${(dx / 1000).toFixed(2)}m`
    const fy = `${dy >= 0 ? '+' : ''}${(dy / 1000).toFixed(2)}m`
    parts.push(`平移 ${fx}, ${fy}`)
  }
  message.value = parts.length ? `已对齐到第一象限（${parts.join('，')}）` : '已对齐到第一象限'
  bumpTick()
  fit()
}

function openMarkVehicleModal() {
  if (!session.value || !canUseVehiclePose.value) return
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  markGroup.value = 'PathPoint'
  markName.value = session.value.generateUniqueName('PathPoint')
  markModalOpen.value = true
}

function confirmMarkAtVehicle() {
  if (!session.value || !canUseVehiclePose.value) return
  const [x, y, yaw] = robot.pose
  const uid = session.value.addObjectAtPose(
    markGroup.value,
    { x, y, yaw },
    markName.value.trim() || undefined
  )
  selectedId.value = uid
  sidePanel.value = ''
  markModalOpen.value = false
  view.cx = x
  view.cy = y
  bumpTick()
  syncDraft()
  message.value = `已在当前车位添加 ${label(markGroup.value)}「${selected.value?.name || ''}」`
  scheduleDraw()
}

function openSaveAs() {
  const stem = (currentVehicleMapName.value || props.vehicleMapName || props.name || 'map').replace(/\.json$/i, '')
  saveAsName.value = `${stem}-copy.json`
  saveAsActivate.value = false
  saveAsError.value = ''
  saveAsModalOpen.value = true
}

async function confirmSaveAs() {
  if (!session.value || !saveAsName.value.trim()) return
  saveState.value = 'saving'
  message.value = ''
  try {
    const payload = session.value.toMap()
    const saved = await saveVehicleMapAs(saveAsName.value.trim(), payload.map, {
      overwrite: false,
      activate: saveAsActivate.value
    })
    saveAsModalOpen.value = false
    session.value.markSaved()
    saveState.value = 'saved'
    // 将编辑器重新绑定到另存后的新地图文件，避免后续继续保存回原文件
    currentVehicleMapName.value = saved.name
    currentDisplayName.value = saved.displayName || saved.name.replace(/\.json$/i, '')
    const act = saved.activation
    const reloaded = !!act?.reloaded
    currentIsActive.value = !!(saved.isActive || saved.isConfigured || saved.isLoaded || reloaded)
    if (!currentIsActive.value) {
      showVehicleOverlay.value = false
    }
    if (saveAsActivate.value) {
      if (act && act.succeed === false) {
        message.value = `已另存为「${saved.name}」，但设为当前地图失败：${saved.reloadMessage || act.message || '车端拒绝'}`
      } else if (reloaded) {
        message.value = `已另存为「${saved.name}」并切换为当前地图`
        void robot.refreshMap(saved.name)
      } else {
        message.value = `已另存为「${saved.name}」并写入 map.json（车端离线，上线后生效）`
      }
    } else {
      message.value = `已另存为「${saved.name}」`
    }
    emit('saved', {
      projectId: props.projectId,
      name: saved.name,
      reloaded,
      savedAs: true
    })
  } catch (err: any) {
    saveState.value = session.value.dirty ? 'unsaved' : 'saved'
    const msg = err?.response?.data?.message || err?.response?.data?.error || err?.message || '另存为失败'
    saveAsError.value = msg
    message.value = msg
  }
}

async function save(reloadImmediately = false) {
  if (!session.value) return
  saveState.value = 'saving'
  message.value = ''
  try {
    const payload = session.value.toMap()
    if (props.mode === 'vehicle') {
      const targetName = currentVehicleMapName.value || props.vehicleMapName || props.name
      const res = await saveVehicleMap(targetName, payload.map, {
        reload: reloadImmediately,
        ...(props.vehicleMapDimension === '3d'
          ? { map2dFromLocalization: payload.map2dFromLocalization }
          : {})
      })
      session.value.markSaved()
      saveState.value = 'saved'
      currentIsActive.value = !!(res.isActive || res.isConfigured || res.isLoaded)
      if (reloadImmediately) {
        const isAsyncLoading = res.activation?.status === 'loading' || res.activation?.accepted
        message.value = res.reloaded
          ? '已保存并重载车端缓存'
          : isAsyncLoading
            ? res.activation?.message || '已保存并提交 3D 地图加载请求，等待定位节点生效'
            : res.reloadMessage || '地图已保存，但车端未重载'
        if (res.reloaded) void robot.refreshMap(res.name)
        emit('saved', { projectId: props.projectId, name: res.name, reloaded: !!res.reloaded })
      } else if (res.isActive || currentIsActive.value) {
        message.value = '当前使用地图已保存（已自动备份）'
        reloadError.value = ''
        reloadPromptOpen.value = true
        emit('saved', { projectId: props.projectId, name: res.name, reloaded: false })
      } else {
        message.value = '地图已保存（已自动备份原版本）'
        emit('saved', { projectId: props.projectId, name: res.name, reloaded: false })
      }
      return
    }
    const saved = await saveMapRevision(props.projectId, {
      name: props.name,
      ...payload,
      editLog: []
    })
    session.value.markSaved()
    saveState.value = 'saved'
    message.value = '草稿修订已保存'
    emit('saved', saved)
  } catch (error: any) {
    saveState.value = 'unsaved'
    message.value =
      error?.response?.data?.message ||
      error?.response?.data?.error?.message ||
      error?.response?.data?.error ||
      '保存失败'
  }
}

async function triggerActiveReload() {
  const targetName = currentVehicleMapName.value || props.vehicleMapName || props.name
  if (!targetName) return
  reloading.value = true
  reloadError.value = ''
  try {
    const res = await activateVehicleMap(targetName)
    reloadPromptOpen.value = false
    message.value = res.message || (res.status === 'loading' ? '已提交 3D 地图加载请求，等待定位节点生效' : '已刷新车端地图缓存')
    if (res.reloaded) {
      await robot.refreshMap(res.name || targetName)
    }
    emit('saved', { projectId: props.projectId, name: targetName, reloaded: !!res.reloaded })
  } catch (err: any) {
    const msg = err?.response?.data?.message || err?.response?.data?.error || err?.message || '车端重载失败'
    reloadError.value = msg
    message.value = msg
  } finally {
    reloading.value = false
  }
}

async function back() {
  if (saveState.value === 'unsaved') {
    try {
      await ElMessageBox.confirm('当前有未保存的地图修改，确定离开编辑器？', '离开编辑', {
        type: 'warning',
        confirmButtonText: '确定离开',
        cancelButtonText: '继续编辑'
      })
    } catch {
      return
    }
  }
  emit('back')
}

function fit() {
  const el = canvas.value
  const current = session.value
  if (!el || !current) return
  const width = el.clientWidth || 800
  const height = el.clientHeight || 600
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity

  for (let i = 0; i < current.points.length; i += 1) {
    const p = current.points[i]
    if (p.x < minX) minX = p.x
    if (p.x > maxX) maxX = p.x
    if (p.y < minY) minY = p.y
    if (p.y > maxY) maxY = p.y
  }
  for (const obj of current.objects) {
    if (obj.kind === 'raw') continue
    const c = objectCenter(obj)
    if (c.x < minX) minX = c.x
    if (c.x > maxX) maxX = c.x
    if (c.y < minY) minY = c.y
    if (c.y > maxY) maxY = c.y
  }
  if (!Number.isFinite(minX) || maxX <= minX || maxY <= minY) {
    view.cx = 0
    view.cy = 0
    view.scale = 0.08
    scaleText.value = view.scale.toFixed(4)
    scheduleDraw()
    return
  }
  const rawSpan = Math.max(maxX - minX, maxY - minY, 1000)
  // 当地图位于第一象限且紧邻原点时，将 (0,0) 纳入初始视口，便于直观确认第一象限坐标轴
  const fitMinX = minX >= 0 && minX <= rawSpan * 0.25 ? 0 : minX
  const fitMinY = minY >= 0 && minY <= rawSpan * 0.25 ? 0 : minY
  view.cx = (fitMinX + maxX) / 2
  view.cy = (fitMinY + maxY) / 2
  const spanX = Math.max(1000, maxX - fitMinX)
  const spanY = Math.max(1000, maxY - fitMinY)
  view.scale = Math.max(0.005, Math.min(5, Math.min((width - 80) / spanX, (height - 80) / spanY)))
  scaleText.value = view.scale.toFixed(4)
  scheduleDraw()
}

// ---- 离屏障碍点云缓存（28 万点一次预渲染） ----
function ensureObsCache() {
  const current = session.value
  const themeKey = isLightTheme.value ? 'light' : 'dark'
  if (!current) {
    obsCanvas = null
    obsMeta = null
    return
  }
  if (obsCanvas && obsCacheVersion === current.pointsVersion && obsCacheTheme === themeKey) {
    return
  }
  obsCacheVersion = current.pointsVersion
  obsCacheTheme = themeKey

  const pts = current.points
  if (!pts.length) {
    obsCanvas = null
    obsMeta = null
    return
  }
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  for (let i = 0; i < pts.length; i += 1) {
    const p = pts[i]
    if (p.x < minX) minX = p.x
    if (p.x > maxX) maxX = p.x
    if (p.y < minY) minY = p.y
    if (p.y > maxY) maxY = p.y
  }
  const res = Math.max(10, current.resolution || 20)
  const spanX = Math.max(res, maxX - minX)
  const spanY = Math.max(res, maxY - minY)
  const maxTex = 4096
  const scale = Math.min(1 / res, (maxTex - 4) / spanX, (maxTex - 4) / spanY)
  const w = Math.max(2, Math.ceil(spanX * scale) + 2)
  const h = Math.max(2, Math.ceil(spanY * scale) + 2)

  const off = document.createElement('canvas')
  off.width = w
  off.height = h
  const octx = off.getContext('2d')
  if (!octx) return

  const img = octx.createImageData(w, h)
  const data = img.data
  const cr = isLightTheme.value ? 26 : 226
  const cg = isLightTheme.value ? 39 : 238
  const cb = isLightTheme.value ? 56 : 250

  for (let i = 0; i < pts.length; i += 1) {
    const p = pts[i]
    const px = Math.round((p.x - minX) * scale) + 1
    const py = Math.round((maxY - p.y) * scale) + 1
    if (px >= 0 && px < w && py >= 0 && py < h) {
      const idx = (py * w + px) * 4
      data[idx] = cr
      data[idx + 1] = cg
      data[idx + 2] = cb
      data[idx + 3] = 255
    }
  }
  octx.putImageData(img, 0, 0)
  obsCanvas = off
  obsMeta = { minX: minX - 1 / scale, maxY: maxY + 1 / scale, scale, w, h }
}

function scheduleDraw() {
  if (rafId) return
  rafId = requestAnimationFrame(() => {
    rafId = 0
    draw()
  })
}

function syncCanvasSize() {
  const el = canvas.value
  const stage = stageRef.value
  if (!el || !stage) return
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  const w = Math.max(1, stage.clientWidth)
  const h = Math.max(1, stage.clientHeight)
  const targetW = Math.round(w * dpr)
  const targetH = Math.round(h * dpr)
  if (el.width !== targetW || el.height !== targetH) {
    el.width = targetW
    el.height = targetH
  }
}

function draw() {
  const el = canvas.value
  const current = session.value
  if (!el || !current) return
  const ctx = el.getContext('2d')
  if (!ctx) return

  syncCanvasSize()
  const dpr = el.width / Math.max(1, el.clientWidth)
  const width = el.clientWidth
  const height = el.clientHeight
  scaleText.value = view.scale.toFixed(4)

  ctx.save()
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)

  const light = isLightTheme.value
  ctx.fillStyle = light ? '#f3f6fb' : '#0b1220'
  ctx.fillRect(0, 0, width, height)

  const previewActive = sidePanel.value === 'transform' && hasTransformPreviewDelta.value
  const activeRigid = previewActive ? previewOriginRigid.value : null
  const activeYawOffset = previewActive ? previewYawDeg.value : 0

  // 1. 参考网格与坐标原点轴（保持静止，作为变换参照）
  if (showGrid.value) {
    drawGrid(ctx, width, height, light)
  }

  // 2. 离屏障碍点云整图 blit（变换模式下叠加原位置虚影 + 实时矩阵预览）
  ensureObsCache()
  if (obsCanvas && obsMeta) {
    const drawW = (obsMeta.w / obsMeta.scale) * view.scale
    const drawH = (obsMeta.h / obsMeta.scale) * view.scale
    if (previewActive && showTransformGhost.value) {
      const [gx, gy] = screenFromWorld(obsMeta.minX, obsMeta.maxY, width, height)
      ctx.save()
      ctx.globalAlpha = light ? 0.24 : 0.22
      ctx.imageSmoothingEnabled = view.scale < 0.08
      ctx.drawImage(obsCanvas, gx, gy, drawW, drawH)
      ctx.restore()
      const origBounds = transformBaseBounds.value
      if (origBounds) {
        const [bx1, by1] = screenFromWorld(origBounds.minX, origBounds.maxY, width, height)
        const [bx2, by2] = screenFromWorld(origBounds.maxX, origBounds.minY, width, height)
        ctx.save()
        ctx.strokeStyle = light ? 'rgba(100, 116, 139, 0.45)' : 'rgba(148, 163, 184, 0.35)'
        ctx.lineWidth = 1.2
        ctx.setLineDash([5, 5])
        ctx.strokeRect(bx1, by1, bx2 - bx1, by2 - by1)
        ctx.restore()
      }
    }

    if (activeRigid) {
      const tl = applyRigidPoint({ x: obsMeta.minX, y: obsMeta.maxY }, activeRigid)
      const [sx, sy] = screenFromWorld(tl.x, tl.y, width, height)
      ctx.save()
      ctx.translate(sx, sy)
      ctx.rotate(-activeRigid.yawRad)
      ctx.imageSmoothingEnabled = view.scale < 0.08
      ctx.drawImage(obsCanvas, 0, 0, drawW, drawH)
      ctx.restore()
      ctx.imageSmoothingEnabled = true
    } else {
      const [sx, sy] = screenFromWorld(obsMeta.minX, obsMeta.maxY, width, height)
      ctx.imageSmoothingEnabled = view.scale < 0.08
      ctx.drawImage(obsCanvas, sx, sy, drawW, drawH)
      ctx.imageSmoothingEnabled = true
    }
  }

  // 3. 车端安全区（只读叠加）与定位功能区
  for (const obj of current.objects) {
    if (!visible(obj)) continue
    if (obj.kind === 'safety-area') drawSafetyArea(ctx, obj, width, height, light, activeRigid)
    else if (obj.kind === 'zone')
      drawZone(ctx, obj, width, height, obj.uid === selectedId.value, light, activeRigid)
  }

  // 4. PathPoint 路网连线（支持直线与贝塞尔曲线 + 方向箭头）
  drawPathEdges(ctx, current.objects, width, height, light, activeRigid)

  // 5. 点位与特征线对象（充电桩/停靠点后置绘制，避免被同坐标路径点遮挡）
  const visiblePathPts = current.objects.filter(
    (obj) => obj.kind === 'path' && obj.position && visible(obj)
  )
  const deferredCharges: Sem[] = []
  for (const obj of current.objects) {
    if (!visible(obj)) continue
    if (obj.kind === 'safety-area' || obj.kind === 'zone' || obj.kind === 'raw') continue
    if (obj.kind === 'dock' || obj.kind === 'charge') {
      deferredCharges.push(obj)
      continue
    }
    drawSemanticObject(
      ctx,
      obj,
      width,
      height,
      obj.uid === selectedId.value,
      obj.uid === linkFromUid.value,
      light,
      false,
      activeRigid,
      activeYawOffset
    )
  }
  for (const obj of deferredCharges) {
    const labelBelow = Boolean(
      obj.position &&
        visiblePathPts.some(
          (p) => Math.hypot(p.position!.x - obj.position!.x, p.position!.y - obj.position!.y) <= 200
        )
    )
    drawSemanticObject(
      ctx,
      obj,
      width,
      height,
      obj.uid === selectedId.value,
      obj.uid === linkFromUid.value,
      light,
      labelBelow,
      activeRigid,
      activeYawOffset
    )
  }

  // 6. 选中对象的可视化朝向旋转手柄
  if (selected.value && !selected.value.readonly && sidePanel.value !== 'transform') {
    const yh = yawHandleWorld(selected.value)
    if (yh && selected.value.position) {
      const [ox, oy] = screenFromWorld(selected.value.position.x, selected.value.position.y, width, height)
      const [hx, hy] = screenFromWorld(yh.x, yh.y, width, height)
      ctx.save()
      ctx.strokeStyle = '#f59e0b'
      ctx.lineWidth = 2.2
      ctx.beginPath()
      ctx.moveTo(ox, oy)
      ctx.lineTo(hx, hy)
      ctx.stroke()
      ctx.fillStyle = '#f59e0b'
      ctx.beginPath()
      ctx.arc(hx, hy, touchUi.value ? 10 : 7, 0, Math.PI * 2)
      ctx.fill()
      ctx.strokeStyle = '#ffffff'
      ctx.lineWidth = 2
      ctx.stroke()
      ctx.restore()
    }
  }

  // 7. 实时车体位姿与激光叠加（保持静止，便于将地图对齐到真实激光扫描）
  if (showVehicleOverlay.value && canUseVehiclePose.value) {
    drawVehicleOverlay(ctx, width, height)
  }

  // 8. 整图变换交互框 / 旋转手柄 / 两点拉平参考线
  if (sidePanel.value === 'transform') {
    drawTransformGizmo(ctx, width, height, light)
  }

  // 9. 实时笔刷 / 橡皮 / 画墙 / 框删预览
  drawStrokePreview(ctx, width, height, light)

  ctx.restore()
}

function mapScreenPoint(
  x: number,
  y: number,
  width: number,
  height: number,
  rigid: Rigid | null
): [number, number] {
  if (!rigid) return screenFromWorld(x, y, width, height)
  const p = applyRigidPoint({ x, y }, rigid)
  return screenFromWorld(p.x, p.y, width, height)
}

function drawGrid(ctx: CanvasRenderingContext2D, width: number, height: number, light: boolean) {
  const minPx = 48
  const rawWorld = minPx / Math.max(view.scale, 1e-4)
  const steps = [250, 500, 1000, 2000, 5000, 10000, 20000]
  let step = steps[steps.length - 1]
  for (const st of steps) {
    if (st >= rawWorld) {
      step = st
      break
    }
  }
  const halfW = width / 2 / view.scale
  const halfH = height / 2 / view.scale
  const startX = Math.floor((view.cx - halfW) / step) * step
  const endX = Math.ceil((view.cx + halfW) / step) * step
  const startY = Math.floor((view.cy - halfH) / step) * step
  const endY = Math.ceil((view.cy + halfH) / step) * step

  ctx.strokeStyle = light ? 'rgba(15, 29, 54, 0.07)' : 'rgba(148, 163, 184, 0.09)'
  ctx.lineWidth = 1
  ctx.beginPath()
  for (let x = startX; x <= endX; x += step) {
    const [sx] = screenFromWorld(x, 0, width, height)
    ctx.moveTo(sx, 0)
    ctx.lineTo(sx, height)
  }
  for (let y = startY; y <= endY; y += step) {
    const [, sy] = screenFromWorld(0, y, width, height)
    ctx.moveTo(0, sy)
    ctx.lineTo(width, sy)
  }
  ctx.stroke()

  // 贯穿视口的 X=0 / Y=0 坐标轴与非第一象限淡色提示
  const [ox, oy] = screenFromWorld(0, 0, width, height)
  ctx.save()
  const negFill = light ? 'rgba(239, 68, 68, 0.04)' : 'rgba(239, 68, 68, 0.065)'
  ctx.fillStyle = negFill
  if (ox > 0) {
    ctx.fillRect(0, 0, Math.min(ox, width), height)
  }
  if (oy < height) {
    const startXNeg = Math.max(0, ox)
    if (startXNeg < width) {
      ctx.fillRect(startXNeg, Math.max(0, oy), width - startXNeg, height - Math.max(0, oy))
    }
  }

  // Y = 0（X 轴）：正半轴实线，负半轴虚线
  if (oy >= -2 && oy <= height + 2) {
    ctx.lineWidth = 1.6
    if (ox > 0) {
      ctx.strokeStyle = 'rgba(239, 68, 68, 0.32)'
      ctx.setLineDash([5, 5])
      ctx.beginPath()
      ctx.moveTo(0, oy)
      ctx.lineTo(Math.min(ox, width), oy)
      ctx.stroke()
    }
    if (ox < width) {
      ctx.strokeStyle = 'rgba(239, 68, 68, 0.78)'
      ctx.setLineDash([])
      ctx.beginPath()
      ctx.moveTo(Math.max(0, ox), oy)
      ctx.lineTo(width, oy)
      ctx.stroke()
    }
  }

  // X = 0（Y 轴）：正半轴实线，负半轴虚线
  if (ox >= -2 && ox <= width + 2) {
    ctx.lineWidth = 1.6
    if (oy < height) {
      ctx.strokeStyle = 'rgba(34, 197, 94, 0.32)'
      ctx.setLineDash([5, 5])
      ctx.beginPath()
      ctx.moveTo(ox, Math.max(0, oy))
      ctx.lineTo(ox, height)
      ctx.stroke()
    }
    if (oy > 0) {
      ctx.strokeStyle = 'rgba(34, 197, 94, 0.78)'
      ctx.setLineDash([])
      ctx.beginPath()
      ctx.moveTo(ox, Math.min(oy, height))
      ctx.lineTo(ox, 0)
      ctx.stroke()
    }
  }

  // 原点 (0, 0) 强调标记与方向标签
  if (ox >= -24 && ox <= width + 24 && oy >= -24 && oy <= height + 24) {
    ctx.setLineDash([])
    ctx.fillStyle = light ? '#0f172a' : '#f8fafc'
    ctx.beginPath()
    ctx.arc(ox, oy, 3.5, 0, Math.PI * 2)
    ctx.fill()
    ctx.font = '700 11px sans-serif'
    ctx.fillStyle = light ? 'rgba(15, 23, 42, 0.75)' : 'rgba(226, 232, 240, 0.85)'
    ctx.fillText('(0,0)', ox + 6, oy + 14)
    ctx.fillStyle = 'rgba(239, 68, 68, 0.9)'
    ctx.fillText('+X', ox + 28, oy - 5)
    ctx.fillStyle = 'rgba(34, 197, 94, 0.9)'
    ctx.fillText('+Y', ox + 6, oy - 22)
  }
  ctx.restore()
}

function drawSafetyArea(
  ctx: CanvasRenderingContext2D,
  obj: Sem,
  width: number,
  height: number,
  light: boolean,
  rigid: Rigid | null = null
) {
  const isDanger = obj.group === 'ForbiddenArea' || obj.group === 'ForbiddenLine'
  const isSpeed = obj.group === 'VelLimitArea'
  const stroke = isDanger ? '#ef4444' : isSpeed ? '#f59e0b' : '#ea580c'
  const fill = isDanger
    ? 'rgba(239, 68, 68, 0.12)'
    : isSpeed
      ? 'rgba(245, 158, 11, 0.12)'
      : 'rgba(234, 88, 12, 0.10)'

  ctx.save()
  ctx.strokeStyle = stroke
  ctx.fillStyle = fill
  ctx.lineWidth = 1.6
  ctx.setLineDash([6, 4])

  if (obj.start && obj.end) {
    const [x1, y1] = mapScreenPoint(obj.start.x, obj.start.y, width, height, rigid)
    const [x2, y2] = mapScreenPoint(obj.end.x, obj.end.y, width, height, rigid)
    ctx.beginPath()
    ctx.moveTo(x1, y1)
    ctx.lineTo(x2, y2)
    ctx.stroke()
  } else if (obj.polygon && obj.polygon.length >= 3) {
    let minSx = Infinity
    let maxSx = -Infinity
    let minSy = Infinity
    let maxSy = -Infinity
    ctx.beginPath()
    obj.polygon.forEach((pt, idx) => {
      const [px, py] = mapScreenPoint(pt.x, pt.y, width, height, rigid)
      if (px < minSx) minSx = px
      if (px > maxSx) maxSx = px
      if (py < minSy) minSy = py
      if (py > maxSy) maxSy = py
      if (idx === 0) ctx.moveTo(px, py)
      else ctx.lineTo(px, py)
    })
    ctx.closePath()
    ctx.fill()
    ctx.stroke()
    if (maxSx - minSx > 48 && maxSy - minSy > 22) {
      ctx.setLineDash([])
      ctx.font = '600 11px sans-serif'
      ctx.fillStyle = light ? '#9a3412' : '#fdba74'
      ctx.fillText(obj.name || groupLabel(obj.group), minSx + 6, minSy + 14)
    }
  } else if (obj.min && obj.max) {
    const corners: [number, number][] = [
      mapScreenPoint(obj.min.x, obj.max.y, width, height, rigid),
      mapScreenPoint(obj.max.x, obj.max.y, width, height, rigid),
      mapScreenPoint(obj.max.x, obj.min.y, width, height, rigid),
      mapScreenPoint(obj.min.x, obj.min.y, width, height, rigid)
    ]
    ctx.beginPath()
    corners.forEach(([px, py], idx) => {
      if (idx === 0) ctx.moveTo(px, py)
      else ctx.lineTo(px, py)
    })
    ctx.closePath()
    ctx.fill()
    ctx.stroke()
    const xs = corners.map((c) => c[0])
    const ys = corners.map((c) => c[1])
    const minSx = Math.min(...xs)
    const maxSx = Math.max(...xs)
    const minSy = Math.min(...ys)
    const maxSy = Math.max(...ys)
    if (maxSx - minSx > 48 && maxSy - minSy > 22) {
      ctx.setLineDash([])
      ctx.font = '600 11px sans-serif'
      ctx.fillStyle = light ? '#9a3412' : '#fdba74'
      ctx.fillText(obj.name || groupLabel(obj.group), minSx + 6, minSy + 14)
    }
  } else if (obj.position) {
    const [px, py] = mapScreenPoint(obj.position.x, obj.position.y, width, height, rigid)
    ctx.setLineDash([])
    ctx.beginPath()
    ctx.arc(px, py, 7, 0, Math.PI * 2)
    ctx.fill()
    ctx.stroke()
    ctx.font = '600 11px sans-serif'
    ctx.fillStyle = light ? '#9a3412' : '#fdba74'
    ctx.fillText(obj.name || groupLabel(obj.group), px + 10, py + 4)
  }
  ctx.restore()
}

function drawZone(
  ctx: CanvasRenderingContext2D,
  obj: Sem,
  width: number,
  height: number,
  isSelected: boolean,
  light: boolean,
  rigid: Rigid | null = null
) {
  if (!obj.min || !obj.max) return
  const corners: [number, number][] = [
    mapScreenPoint(obj.min.x, obj.max.y, width, height, rigid),
    mapScreenPoint(obj.max.x, obj.max.y, width, height, rigid),
    mapScreenPoint(obj.max.x, obj.min.y, width, height, rigid),
    mapScreenPoint(obj.min.x, obj.min.y, width, height, rigid)
  ]
  ctx.save()
  ctx.strokeStyle = isSelected ? '#f59e0b' : '#38bdf8'
  ctx.fillStyle = isSelected ? 'rgba(245, 158, 11, 0.16)' : 'rgba(56, 189, 248, 0.10)'
  ctx.lineWidth = isSelected ? 2.4 : 1.5
  ctx.beginPath()
  corners.forEach(([cx, cy], idx) => {
    if (idx === 0) ctx.moveTo(cx, cy)
    else ctx.lineTo(cx, cy)
  })
  ctx.closePath()
  ctx.fill()
  ctx.stroke()
  const xs = corners.map((c) => c[0])
  const ys = corners.map((c) => c[1])
  const minSx = Math.min(...xs)
  const maxSx = Math.max(...xs)
  const minSy = Math.min(...ys)
  if (maxSx - minSx > 40) {
    ctx.font = '600 11px sans-serif'
    ctx.fillStyle = light ? '#0369a1' : '#7dd3fc'
    ctx.fillText(obj.name || groupLabel(obj.group), minSx + 6, minSy + 14)
  }
  if (isSelected && !rigid) {
    ctx.fillStyle = '#f59e0b'
    for (const [cx, cy] of corners) {
      ctx.fillRect(cx - 5, cy - 5, 10, 10)
    }
  }
  ctx.restore()
}

function drawPathEdges(
  ctx: CanvasRenderingContext2D,
  objects: Sem[],
  width: number,
  height: number,
  light: boolean,
  rigid: Rigid | null = null
) {
  const byName = new Map<string, Sem>()
  for (const obj of objects) {
    if (obj.kind === 'path' && obj.name && visible(obj) && obj.position) {
      byName.set(obj.name, obj)
    }
  }
  if (!byName.size) return

  ctx.save()
  ctx.lineWidth = 2
  for (const obj of byName.values()) {
    const a = obj.position!
    const aWorld = rigid ? applyRigidPoint(a, rigid) : a
    const [ax, ay] = screenFromWorld(aWorld.x, aWorld.y, width, height)
    for (const conn of obj.connections || []) {
      const target = byName.get(conn.name)
      if (!target?.position) continue
      const b = target.position
      const [bx, by] = mapScreenPoint(b.x, b.y, width, height, rigid)
      const isBack = (conn.posture || '').endsWith(':B')
      ctx.strokeStyle = isBack
        ? light
          ? 'rgba(217, 119, 6, 0.78)'
          : 'rgba(251, 191, 36, 0.75)'
        : light
          ? 'rgba(2, 132, 199, 0.72)'
          : 'rgba(56, 189, 248, 0.72)'

      const isBezier =
        Number(conn.type) === 1 &&
        ((Number(conn.x1) || 0) !== 0 ||
          (Number(conn.y1) || 0) !== 0 ||
          (Number(conn.x2) || 0) !== 0 ||
          (Number(conn.y2) || 0) !== 0)

      ctx.beginPath()
      ctx.moveTo(ax, ay)
      let c1x = ax
      let c1y = ay
      let c2x = bx
      let c2y = by
      if (isBezier) {
        const raw1 = { x: Number(conn.x1) || 0, y: Number(conn.y1) || 0 }
        const raw2 = { x: Number(conn.x2) || 0, y: Number(conn.y2) || 0 }
        const rot1 = rigid ? rotatePoint(raw1, rigid.yawRad) : raw1
        const rot2 = rigid ? rotatePoint(raw2, rigid.yawRad) : raw2
        ;[c1x, c1y] = screenFromWorld(aWorld.x + rot1.x, aWorld.y + rot1.y, width, height)
        ;[c2x, c2y] = screenFromWorld(aWorld.x + rot2.x, aWorld.y + rot2.y, width, height)
        ctx.bezierCurveTo(c1x, c1y, c2x, c2y, bx, by)
      } else {
        ctx.lineTo(bx, by)
      }
      ctx.stroke()

      // 线段/贝塞尔曲线中点（t=0.5 精确点位与切向）绘制方向箭头
      const segLen = Math.hypot(bx - ax, by - ay)
      if (segLen > 34) {
        const mx = isBezier ? (ax + 3 * c1x + 3 * c2x + bx) / 8 : (ax + bx) / 2
        const my = isBezier ? (ay + 3 * c1y + 3 * c2y + by) / 8 : (ay + by) / 2
        const txDir = isBezier ? 0.75 * (-ax - c1x + c2x + bx) : bx - ax
        const tyDir = isBezier ? 0.75 * (-ay - c1y + c2y + by) : by - ay
        const ang = Math.atan2(tyDir, txDir)
        ctx.fillStyle = ctx.strokeStyle
        ctx.beginPath()
        ctx.moveTo(mx + Math.cos(ang) * 6, my + Math.sin(ang) * 6)
        ctx.lineTo(mx + Math.cos(ang + 2.5) * 5, my + Math.sin(ang + 2.5) * 5)
        ctx.lineTo(mx + Math.cos(ang - 2.5) * 5, my + Math.sin(ang - 2.5) * 5)
        ctx.closePath()
        ctx.fill()
      }
    }
  }
  ctx.restore()
}

function drawSemanticObject(
  ctx: CanvasRenderingContext2D,
  obj: Sem,
  width: number,
  height: number,
  isSelected: boolean,
  isLinkOrigin: boolean,
  light: boolean,
  labelBelow = false,
  rigid: Rigid | null = null,
  yawOffsetDeg = 0
) {
  ctx.save()

  if (obj.kind === 'feature-line' && obj.start && obj.end) {
    const [x1, y1] = mapScreenPoint(obj.start.x, obj.start.y, width, height, rigid)
    const [x2, y2] = mapScreenPoint(obj.end.x, obj.end.y, width, height, rigid)
    ctx.strokeStyle = isSelected ? '#f59e0b' : '#c084fc'
    ctx.lineWidth = isSelected ? 3.5 : 2.5
    ctx.beginPath()
    ctx.moveTo(x1, y1)
    ctx.lineTo(x2, y2)
    ctx.stroke()
    if (isSelected && !rigid) {
      ctx.fillStyle = '#f59e0b'
      ctx.beginPath()
      ctx.arc(x1, y1, 6, 0, Math.PI * 2)
      ctx.arc(x2, y2, 6, 0, Math.PI * 2)
      ctx.fill()
    }
    ctx.restore()
    return
  }

  if (!obj.position) {
    ctx.restore()
    return
  }

  const [sx, sy] = mapScreenPoint(obj.position.x, obj.position.y, width, height, rigid)
  if (sx < -40 || sx > width + 40 || sy < -40 || sy > height + 40) {
    ctx.restore()
    return
  }

  const colorMap: Record<string, string> = {
    path: light ? '#0d9488' : '#2dd4bf',
    goal: light ? '#2563eb' : '#60a5fa',
    dock: light ? '#d97706' : '#fbbf24',
    charge: light ? '#059669' : '#34d399',
    reflector: '#ec4899',
    pole: '#a855f7',
    'qr-code': '#06b6d4'
  }
  const color = isSelected ? '#f59e0b' : colorMap[obj.kind] || '#2dd4bf'

  // 连线起点或选中高亮光晕
  if (isSelected || isLinkOrigin) {
    ctx.fillStyle = isLinkOrigin ? 'rgba(56, 189, 248, 0.28)' : 'rgba(245, 158, 11, 0.24)'
    ctx.beginPath()
    ctx.arc(sx, sy, 16, 0, Math.PI * 2)
    ctx.fill()
  }

  // 朝向箭头
  if (obj.kind === 'path' || obj.kind === 'goal' || obj.kind === 'dock' || obj.kind === 'charge') {
    const rad = (((obj.yaw || 0) + yawOffsetDeg) * Math.PI) / 180
    const len = 18
    const ax = sx + Math.cos(rad) * len
    const ay = sy - Math.sin(rad) * len
    ctx.strokeStyle = color
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(sx, sy)
    ctx.lineTo(ax, ay)
    ctx.stroke()
  }

  // 语义图形
  ctx.fillStyle = color
  ctx.strokeStyle = light ? '#ffffff' : '#0f172a'
  ctx.lineWidth = 2
  if (obj.kind === 'goal') {
    ctx.beginPath()
    ctx.moveTo(sx, sy - 9)
    ctx.lineTo(sx + 8, sy)
    ctx.lineTo(sx, sy + 9)
    ctx.lineTo(sx - 8, sy)
    ctx.closePath()
    ctx.fill()
    ctx.stroke()
  } else if (obj.kind === 'dock' || obj.kind === 'charge') {
    ctx.beginPath()
    ctx.roundRect(sx - 9, sy - 9, 18, 18, 5)
    ctx.fill()
    ctx.stroke()
    // 充电闪电符号
    ctx.fillStyle = light ? '#ffffff' : '#0f172a'
    ctx.beginPath()
    ctx.moveTo(sx + 1.0, sy - 5.2)
    ctx.lineTo(sx - 3.2, sy + 0.6)
    ctx.lineTo(sx + 0.2, sy + 0.6)
    ctx.lineTo(sx - 1.0, sy + 5.2)
    ctx.lineTo(sx + 3.2, sy - 0.6)
    ctx.lineTo(sx - 0.2, sy - 0.6)
    ctx.closePath()
    ctx.fill()
  } else {
    ctx.beginPath()
    ctx.arc(sx, sy, obj.kind === 'path' ? 7 : 6, 0, Math.PI * 2)
    ctx.fill()
    ctx.stroke()
    if (obj.kind === 'path' && obj.liftWarehouse) {
      ctx.fillStyle = '#ffffff'
      ctx.beginPath()
      ctx.arc(sx, sy, 2.5, 0, Math.PI * 2)
      ctx.fill()
    }
  }

  // 缩放自适应标签（充电点/停靠点始终显示，重合路径点时置于下方）
  const isChargeLike = obj.kind === 'dock' || obj.kind === 'charge'
  if (obj.name && (view.scale >= 0.025 || isSelected || isLinkOrigin || isChargeLike)) {
    const labelText = isChargeLike ? `⚡ ${obj.name}` : obj.name
    ctx.font = isSelected ? '700 12px sans-serif' : '600 11px sans-serif'
    const tw = ctx.measureText(labelText).width
    const padX = 5
    const bx = sx - tw / 2 - padX
    const by = labelBelow ? sy + 13 : sy - 27
    ctx.fillStyle = isSelected
      ? 'rgba(245, 158, 11, 0.94)'
      : light
        ? 'rgba(255, 255, 255, 0.9)'
        : 'rgba(15, 23, 42, 0.86)'
    ctx.beginPath()
    ctx.roundRect(bx, by, tw + padX * 2, 17, 5)
    ctx.fill()
    ctx.fillStyle = isSelected ? '#0f172a' : light ? '#0f172a' : '#f1f5f9'
    ctx.fillText(labelText, bx + padX, by + 12.5)
  }

  ctx.restore()
}

function drawVehicleOverlay(ctx: CanvasRenderingContext2D, width: number, height: number) {
  ctx.save()
  // 实时激光点
  ctx.fillStyle = 'rgba(244, 63, 94, 0.72)'
  ctx.beginPath()
  for (const g of robot.laserGroups) {
    const coords = g.coords
    for (let i = 0; i + 1 < coords.length; i += 2) {
      const [lx, ly] = screenFromWorld(coords[i], coords[i + 1], width, height)
      ctx.rect(lx - 1.5, ly - 1.5, 3, 3)
    }
  }
  ctx.fill()

  // 实时车体位姿与朝向箭头
  const [rx, ry, yaw] = robot.pose
  const [sx, sy] = screenFromWorld(rx, ry, width, height)
  const rad = (yaw * Math.PI) / 180
  ctx.translate(sx, sy)
  ctx.rotate(-rad)
  ctx.fillStyle = 'rgba(37, 99, 235, 0.22)'
  ctx.beginPath()
  ctx.arc(0, 0, 22, 0, Math.PI * 2)
  ctx.fill()
  ctx.fillStyle = '#2563eb'
  ctx.strokeStyle = '#ffffff'
  ctx.lineWidth = 2
  ctx.beginPath()
  ctx.moveTo(15, 0)
  ctx.lineTo(-10, -9)
  ctx.lineTo(-5, 0)
  ctx.lineTo(-10, 9)
  ctx.closePath()
  ctx.fill()
  ctx.stroke()
  ctx.restore()
}

function drawFloatingPill(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  text: string,
  bg: string,
  fg: string
) {
  ctx.save()
  ctx.font = '700 12px sans-serif'
  const tw = ctx.measureText(text).width
  const padX = 8
  const h = 24
  ctx.fillStyle = bg
  ctx.beginPath()
  ctx.roundRect(x - tw / 2 - padX, y - h / 2, tw + padX * 2, h, 7)
  ctx.fill()
  ctx.fillStyle = fg
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.fillText(text, x, y + 0.5)
  ctx.restore()
}

function drawTransformGizmo(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  light: boolean
) {
  const g = getTransformGizmoScreen(width, height)
  if (g) {
    const activePart =
      drag?.kind === 'xform-rotate'
        ? 'rotate'
        : drag?.kind === 'xform-move-x'
          ? 'move-x'
          : drag?.kind === 'xform-move-y'
            ? 'move-y'
            : drag?.kind === 'xform-move'
              ? 'move'
              : transformHoverPart.value

    ctx.save()

    // 1. 变换包围盒（随地图一起平移/旋转）
    ctx.strokeStyle =
      activePart === 'move' ? '#a3e635' : light ? 'rgba(2, 132, 199, 0.85)' : 'rgba(56, 189, 248, 0.85)'
    ctx.fillStyle =
      activePart === 'move'
        ? 'rgba(163, 230, 53, 0.06)'
        : light
          ? 'rgba(2, 132, 199, 0.04)'
          : 'rgba(56, 189, 248, 0.045)'
    ctx.lineWidth = activePart === 'move' ? 2.2 : 1.6
    ctx.setLineDash([7, 5])
    ctx.beginPath()
    g.quad.forEach((pt, idx) => {
      if (idx === 0) ctx.moveTo(pt.x, pt.y)
      else ctx.lineTo(pt.x, pt.y)
    })
    ctx.closePath()
    ctx.fill()
    ctx.stroke()
    ctx.setLineDash([])

    // 四角小标点
    ctx.fillStyle = light ? '#0284c7' : '#38bdf8'
    for (const pt of g.quad) {
      ctx.beginPath()
      ctx.arc(pt.x, pt.y, 3.5, 0, Math.PI * 2)
      ctx.fill()
    }

    if (!straightenMode.value) {
      // 2. 围绕支点的 RViz 风格旋转圆环 + 旋转手柄
      const rotActive = activePart === 'rotate'
      ctx.strokeStyle = rotActive
        ? '#f59e0b'
        : light
          ? 'rgba(217, 119, 6, 0.72)'
          : 'rgba(245, 158, 11, 0.65)'
      ctx.lineWidth = rotActive ? 3.2 : 2
      ctx.setLineDash(rotActive ? [] : [8, 5])
      ctx.beginPath()
      ctx.arc(g.pivot.x, g.pivot.y, g.rotRingR, 0, Math.PI * 2)
      ctx.stroke()
      ctx.setLineDash([])

      // 已旋转角度的高亮扇形弧线
      const yawRad = previewOriginRigid.value.yawRad
      if (Math.abs(yawRad) > 1e-4) {
        ctx.strokeStyle = '#f59e0b'
        ctx.lineWidth = 3.2
        ctx.beginPath()
        ctx.arc(g.pivot.x, g.pivot.y, g.rotRingR, -Math.PI / 4, -Math.PI / 4 - yawRad, yawRad > 0)
        ctx.stroke()
      }

      const rotR = touchUi.value ? 14 : 12
      ctx.fillStyle = rotActive ? '#f59e0b' : light ? '#ffffff' : '#0f172a'
      ctx.strokeStyle = rotActive ? '#ffffff' : '#f59e0b'
      ctx.lineWidth = 2.4
      ctx.beginPath()
      ctx.arc(g.rotHandle.x, g.rotHandle.y, rotR, 0, Math.PI * 2)
      ctx.fill()
      ctx.stroke()

      ctx.fillStyle = rotActive ? '#0f172a' : '#f59e0b'
      ctx.font = `700 ${touchUi.value ? 14 : 12}px sans-serif`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText('⟳', g.rotHandle.x, g.rotHandle.y + 0.5)

      // 旋转进行中浮显实时角度标牌
      if (drag?.kind === 'xform-rotate') {
        ctx.strokeStyle = 'rgba(245, 158, 11, 0.45)'
        ctx.lineWidth = 1.5
        ctx.setLineDash([4, 4])
        ctx.beginPath()
        ctx.moveTo(g.pivot.x, g.pivot.y)
        ctx.lineTo(g.rotHandle.x, g.rotHandle.y)
        ctx.stroke()
        ctx.setLineDash([])

        const sign = previewYawDeg.value > 0 ? '+' : ''
        const badge = `${sign}${formatNumInput(previewYawDeg.value, 1)}°${rotationLocked90.value ? ' (90°锁定)' : ''}`
        drawFloatingPill(ctx, g.rotHandle.x, g.rotHandle.y - 26, badge, '#f59e0b', '#0f172a')
      }

      // 3. 旋转中心十字 + X / Y 单轴平移箭头
      const xActive = activePart === 'move-x'
      const yActive = activePart === 'move-y'

      // +X 红色箭头
      ctx.strokeStyle = xActive ? '#fca5a5' : '#ef4444'
      ctx.fillStyle = xActive ? '#fca5a5' : '#ef4444'
      ctx.lineWidth = xActive ? 3.2 : 2.2
      ctx.beginPath()
      ctx.moveTo(g.pivot.x + 8, g.pivot.y)
      ctx.lineTo(g.xHandle.x, g.xHandle.y)
      ctx.stroke()
      ctx.beginPath()
      ctx.moveTo(g.xHandle.x + 6, g.xHandle.y)
      ctx.lineTo(g.xHandle.x - 5, g.xHandle.y - 5)
      ctx.lineTo(g.xHandle.x - 5, g.xHandle.y + 5)
      ctx.closePath()
      ctx.fill()
      ctx.font = '700 11px sans-serif'
      ctx.textAlign = 'left'
      ctx.textBaseline = 'middle'
      ctx.fillText('X', g.xHandle.x + 9, g.xHandle.y)

      // +Y 绿色箭头
      ctx.strokeStyle = yActive ? '#86efac' : '#22c55e'
      ctx.fillStyle = yActive ? '#86efac' : '#22c55e'
      ctx.lineWidth = yActive ? 3.2 : 2.2
      ctx.beginPath()
      ctx.moveTo(g.pivot.x, g.pivot.y - 8)
      ctx.lineTo(g.yHandle.x, g.yHandle.y)
      ctx.stroke()
      ctx.beginPath()
      ctx.moveTo(g.yHandle.x, g.yHandle.y - 6)
      ctx.lineTo(g.yHandle.x - 5, g.yHandle.y + 5)
      ctx.lineTo(g.yHandle.x + 5, g.yHandle.y + 5)
      ctx.closePath()
      ctx.fill()
      ctx.font = '700 11px sans-serif'
      ctx.textAlign = 'center'
      ctx.textBaseline = 'bottom'
      ctx.fillText('Y', g.yHandle.x, g.yHandle.y - 8)

      // 支点中心圆环
      ctx.fillStyle = light ? '#ffffff' : '#0f172a'
      ctx.strokeStyle = activePart === 'move' ? '#a3e635' : '#38bdf8'
      ctx.lineWidth = 2.2
      ctx.beginPath()
      ctx.arc(g.pivot.x, g.pivot.y, 7, 0, Math.PI * 2)
      ctx.fill()
      ctx.stroke()
      ctx.fillStyle = activePart === 'move' ? '#a3e635' : '#38bdf8'
      ctx.beginPath()
      ctx.arc(g.pivot.x, g.pivot.y, 2.5, 0, Math.PI * 2)
      ctx.fill()

      // 平移进行中浮显当前 X/Y 数值
      if (
        drag?.kind === 'xform-move' ||
        drag?.kind === 'xform-move-x' ||
        drag?.kind === 'xform-move-y'
      ) {
        const sxSign = previewTx.value > 0 ? '+' : ''
        const sySign = previewTy.value > 0 ? '+' : ''
        drawFloatingPill(
          ctx,
          g.pivot.x,
          g.pivot.y + 28,
          `X ${sxSign}${formatNumInput(previewTx.value, 0)} · Y ${sySign}${formatNumInput(previewTy.value, 0)} mm`,
          'rgba(15, 23, 42, 0.92)',
          '#f8fafc'
        )
      }
    }
    ctx.restore()
  }

  // 4. 两点拉平参考线预览
  if (straightenMode.value && straightenStart.value) {
    const endWorld = drag?.kind === 'xform-straighten' ? drag.last : cursorWorld || straightenStart.value
    const [x1, y1] = screenFromWorld(straightenStart.value.x, straightenStart.value.y, width, height)
    const [x2, y2] = screenFromWorld(endWorld.x, endWorld.y, width, height)
    ctx.save()
    ctx.strokeStyle = '#f59e0b'
    ctx.lineWidth = 2.4
    ctx.setLineDash([7, 4])
    ctx.beginPath()
    ctx.moveTo(x1, y1)
    ctx.lineTo(x2, y2)
    ctx.stroke()
    ctx.setLineDash([])
    ctx.fillStyle = '#f59e0b'
    ctx.beginPath()
    ctx.arc(x1, y1, 6, 0, Math.PI * 2)
    ctx.arc(x2, y2, 6, 0, Math.PI * 2)
    ctx.fill()
    if (Math.hypot(x2 - x1, y2 - y1) >= 12) {
      const delta = computeLineStraightenDeltaDeg(straightenStart.value, endWorld)
      const sign = delta >= 0 ? '+' : ''
      drawFloatingPill(
        ctx,
        (x1 + x2) / 2,
        (y1 + y2) / 2 - 20,
        `拉平旋转 ${sign}${delta.toFixed(2)}°`,
        '#f59e0b',
        '#0f172a'
      )
    }
    ctx.restore()
  }
}

function drawStrokePreview(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  light: boolean
) {
  const radPx = Math.max(3, (diameter.value / 2) * view.scale)

  // 光标圈预览（画笔 / 橡皮 / 画墙）
  if (isStrokeTool.value && cursorWorld && !drag) {
    const [cx, cy] = screenFromWorld(cursorWorld.x, cursorWorld.y, width, height)
    ctx.save()
    ctx.strokeStyle = tool.value === 'eraser' ? '#ef4444' : '#3b82f6'
    ctx.fillStyle =
      tool.value === 'eraser' ? 'rgba(239, 68, 68, 0.14)' : 'rgba(59, 130, 246, 0.16)'
    ctx.lineWidth = 1.6
    ctx.beginPath()
    ctx.arc(cx, cy, radPx, 0, Math.PI * 2)
    ctx.fill()
    ctx.stroke()
    ctx.restore()
  }

  if (!drag) return
  ctx.save()
  if (drag.kind === 'box') {
    const [x1, y1] = screenFromWorld(drag.start.x, drag.start.y, width, height)
    const [x2, y2] = screenFromWorld(drag.last.x, drag.last.y, width, height)
    ctx.fillStyle = 'rgba(239, 68, 68, 0.16)'
    ctx.strokeStyle = '#ef4444'
    ctx.lineWidth = 2
    ctx.setLineDash([6, 4])
    ctx.fillRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1))
    ctx.strokeRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1))
  } else if (drag.kind === 'line') {
    const [x1, y1] = screenFromWorld(drag.start.x, drag.start.y, width, height)
    const [x2, y2] = screenFromWorld(drag.last.x, drag.last.y, width, height)
    ctx.strokeStyle = light ? 'rgba(30, 64, 175, 0.55)' : 'rgba(96, 165, 250, 0.65)'
    ctx.lineWidth = radPx * 2
    ctx.lineCap = 'round'
    ctx.beginPath()
    ctx.moveTo(x1, y1)
    ctx.lineTo(x2, y2)
    ctx.stroke()
  } else if ((drag.kind === 'brush' || drag.kind === 'eraser') && drag.path.length) {
    ctx.strokeStyle =
      drag.kind === 'eraser' ? 'rgba(239, 68, 68, 0.45)' : 'rgba(59, 130, 246, 0.55)'
    ctx.lineWidth = radPx * 2
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'
    ctx.beginPath()
    drag.path.forEach((pt, idx) => {
      const [px, py] = screenFromWorld(pt.x, pt.y, width, height)
      if (idx === 0) ctx.moveTo(px, py)
      else ctx.lineTo(px, py)
    })
    ctx.stroke()
  }
  ctx.restore()
}

function initSession() {
  session.value = new MapEditorSession(
    props.map,
    props.transform || { txMm: 0, tyMm: 0, yawRad: 0 }
  )
  currentVehicleMapName.value = props.vehicleMapName || ''
  currentDisplayName.value = props.name || ''
  currentIsActive.value = !!props.isActiveMap
  showVehicleOverlay.value = props.mode === 'vehicle' && !!props.isActiveMap
  diameter.value = Math.max(session.value.resolution, Math.min(2000, 600))
  selectedId.value = ''
  linkFromUid.value = ''
  sidePanel.value = ''
  tx.value = '0'
  ty.value = '0'
  yawDeg.value = '0'
  straightenMode.value = false
  straightenStart.value = null
  transformCanvasMode.value = 'move'
  transformHoverPart.value = ''
  obsCacheVersion = -1
  saveState.value = 'saved'
  message.value = ''
  bumpTick()
  fit()
}

watch(
  () => [props.map, props.vehicleMapName, props.projectId],
  () => initSession()
)

watch(
  () => hmi.settings.theme,
  () => scheduleDraw()
)

watch(
  () => [tx.value, ty.value, yawDeg.value, transformPivotMode.value, showTransformGhost.value],
  () => {
    if (sidePanel.value === 'transform') scheduleDraw()
  }
)

watch(
  () => [robot.pose[0], robot.pose[1], robot.pose[2], robot.laserGroups],
  () => {
    if (showVehicleOverlay.value && canUseVehiclePose.value) scheduleDraw()
  }
)

onMounted(() => {
  robot.acquireLaser()
  window.addEventListener('keyup', onWindowKeyUp)
  initSession()
  if (stageRef.value) {
    resizeObserver = new ResizeObserver(() => {
      syncCanvasSize()
      scheduleDraw()
    })
    resizeObserver.observe(stageRef.value)
  }
})

onBeforeUnmount(() => {
  robot.releaseLaser()
  window.removeEventListener('keyup', onWindowKeyUp)
  window.clearTimeout(longTimer)
  if (rafId) cancelAnimationFrame(rafId)
  resizeObserver?.disconnect()
  if (obsCanvas) {
    obsCanvas.width = 0
    obsCanvas.height = 0
    obsCanvas = null
    obsMeta = null
  }
})
</script>

<style scoped>
.editor {
  --ed-bg: var(--hmi-canvas, #0b1220);
  --ed-panel: var(--hmi-surface-1, #111927);
  --ed-card: var(--hmi-surface-2, #172235);
  --ed-text: var(--hmi-text, #f1f5f9);
  --ed-muted: var(--hmi-muted, #94a3b8);
  --ed-line: var(--hmi-line-strong, rgba(148, 163, 184, 0.24));
  --ed-accent: var(--hmi-accent, #3b82f6);
  --ed-accent-soft: var(--hmi-accent-soft, rgba(59, 130, 246, 0.16));
  --ed-ok: var(--hmi-ok, #34d399);
  --ed-warn: var(--hmi-warn, #fbbf24);
  --ed-danger: var(--hmi-danger, #f87171);

  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--ed-bg);
  color: var(--ed-text);
  overflow: hidden;
  outline: none;
}

.topbar {
  flex: 0 0 56px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 0 12px;
  background: var(--ed-panel);
  border-bottom: 1px solid var(--ed-line);
  z-index: 5;
}

.top-left,
.top-right {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.title-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.map-title {
  font-size: 17px;
  font-weight: 800;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 240px;
}

.state-pill,
.active-pill {
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
}

.state-pill.saved {
  background: rgba(16, 185, 129, 0.16);
  color: var(--ed-ok);
}

.state-pill.unsaved {
  background: rgba(245, 158, 11, 0.2);
  color: var(--ed-warn);
}

.state-pill.saving {
  background: var(--ed-accent-soft);
  color: var(--ed-accent);
}

.active-pill {
  background: var(--ed-accent-soft);
  color: var(--ed-accent);
}

.act-btn {
  min-height: 40px;
  padding: 0 14px;
  border-radius: 10px;
  border: 1px solid var(--ed-line);
  background: var(--ed-card);
  color: var(--ed-text);
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}

.act-btn.ghost:hover:not(:disabled) {
  border-color: var(--ed-accent);
}

.act-btn.on,
.act-btn.accent-soft {
  background: var(--ed-accent-soft);
  border-color: var(--ed-accent);
  color: var(--ed-accent);
}

.act-btn.primary {
  background: var(--ed-accent);
  border-color: var(--ed-accent);
  color: var(--hmi-accent-text, #ffffff);
}

.act-btn.danger-btn {
  background: rgba(239, 68, 68, 0.14);
  border-color: rgba(239, 68, 68, 0.4);
  color: var(--ed-danger);
}

.act-btn:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}

.workspace {
  flex: 1;
  min-height: 0;
  display: flex;
  position: relative;
}

.rail {
  flex: 0 0 72px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 6px 6px;
  background: var(--ed-panel);
  border-right: 1px solid var(--ed-line);
  overflow-y: auto;
  z-index: 4;
}

.rail.collapsed {
  flex: 0 0 54px;
}

.rail-btn {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 1px;
  min-height: 44px;
  padding: 4px 4px;
  border-radius: 10px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--ed-text);
  cursor: pointer;
}

.rail-btn:hover:not(:disabled) {
  background: var(--ed-card);
}

.rail-btn.on {
  background: var(--ed-accent);
  color: var(--hmi-accent-text, #ffffff);
}

.rail-btn.danger-ghost {
  color: var(--ed-danger);
}

.rail-btn.subtle {
  color: var(--ed-muted);
  margin-top: auto;
}

.rail-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.rail-ico {
  font-size: 18px;
  line-height: 1;
}

.rail-txt {
  font-size: 12px;
  font-weight: 700;
}

.rail-sep {
  height: 1px;
  background: var(--ed-line);
  margin: 2px 4px;
}

.stage {
  flex: 1;
  min-width: 0;
  min-height: 0;
  position: relative;
  overflow: hidden;
}

.editor-canvas {
  display: block;
  width: 100%;
  height: 100%;
  touch-action: none;
}

.hover {
  position: absolute;
  pointer-events: none;
  padding: 5px 9px;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.9);
  color: #f8fafc;
  font-size: 13px;
  font-weight: 700;
  z-index: 6;
}

.hint-banner {
  position: absolute;
  top: 10px;
  left: 50%;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 12px;
  border-radius: 12px;
  background: var(--ed-panel);
  border: 1px solid var(--ed-accent);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
  font-size: 13px;
  font-weight: 700;
  z-index: 5;
  max-width: calc(100% - 28px);
  white-space: nowrap;
}

.hint-banner.shifted {
  left: calc((100% - 320px) / 2);
  max-width: calc(100% - 344px);
}

.hint-banner > span {
  overflow: hidden;
  text-overflow: ellipsis;
}

.link-opts {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.toast {
  position: absolute;
  top: 14px;
  left: 50%;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 7px 13px;
  border-radius: 10px;
  background: rgba(15, 23, 42, 0.92);
  color: #f8fafc;
  font-size: 13px;
  font-weight: 600;
  z-index: 7;
  max-width: calc(100% - 28px);
}

.toast.below-hint {
  top: 60px;
}

.toast.shifted {
  left: calc((100% - 320px) / 2);
  max-width: calc(100% - 344px);
}

.toast-close {
  border: none;
  background: transparent;
  color: #cbd5e1;
  font-size: 18px;
  cursor: pointer;
}

.float-bar {
  position: absolute;
  left: 50%;
  bottom: 58px;
  transform: translateX(-50%);
  background: var(--ed-panel);
  border: 1px solid var(--ed-line);
  border-radius: 14px;
  padding: 10px 14px;
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.25);
  z-index: 5;
}

.brush-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  max-width: calc(100% - 140px);
}

.bar-label {
  font-size: 13px;
  font-weight: 700;
  color: var(--ed-muted);
  white-space: nowrap;
}

.preset-row,
.add-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.brush-slider {
  width: 140px;
  accent-color: var(--ed-accent);
}

.num-wrap {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 13px;
}

.num-wrap input {
  width: 68px;
  height: 36px;
  padding: 0 8px;
  border-radius: 8px;
  border: 1px solid var(--ed-line);
  background: var(--ed-card);
  color: var(--ed-text);
  font-weight: 700;
}

.add-bar {
  width: min(640px, calc(100% - 32px));
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.add-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.chip-btn {
  min-height: 32px;
  padding: 0 11px;
  border-radius: 9px;
  border: 1px solid var(--ed-line);
  background: var(--ed-card);
  color: var(--ed-text);
  font-size: 13px;
  font-weight: 700;
  white-space: nowrap;
  cursor: pointer;
}

.chip-btn.lg {
  min-height: 44px;
  padding: 0 16px;
  font-size: 15px;
}

.chip-btn.on {
  background: var(--ed-accent);
  border-color: var(--ed-accent);
  color: var(--hmi-accent-text, #ffffff);
}

.modal-err {
  margin: 0;
  padding: 9px 12px;
  border-radius: 9px;
  background: rgba(239, 68, 68, 0.14);
  border: 1px solid rgba(239, 68, 68, 0.45);
  color: var(--ed-danger, #f87171);
  font-size: 13px;
  line-height: 1.4;
}

.scale-hud {
  position: absolute;
  left: 14px;
  bottom: 14px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 10px;
  border-radius: 9px;
  background: var(--ed-panel);
  border: 1px solid var(--ed-line);
  font-size: 12px;
  font-weight: 700;
  pointer-events: none;
}

.scale-bar {
  height: 6px;
  border: 2px solid var(--ed-text);
  border-top: none;
}

.stats-txt {
  color: var(--ed-muted);
}

.zoom-fab {
  position: absolute;
  right: 14px;
  bottom: 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  z-index: 4;
  transition: right 0.16s ease;
}

.zoom-fab.shifted {
  right: 334px;
}

.fab-btn {
  width: 48px;
  height: 48px;
  border-radius: 12px;
  border: 1px solid var(--ed-line);
  background: var(--ed-panel);
  color: var(--ed-text);
  font-size: 20px;
  font-weight: 800;
  cursor: pointer;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.18);
}

.fab-btn.txt {
  font-size: 13px;
}

.drawer {
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  width: 320px;
  background: var(--ed-panel);
  border-left: 1px solid var(--ed-line);
  box-shadow: -8px 0 28px rgba(0, 0, 0, 0.28);
  overflow-y: auto;
  z-index: 8;
}

.drawer-body {
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.drawer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 16px;
}

.drawer-note {
  margin: 0;
  font-size: 13px;
  color: var(--ed-muted);
  line-height: 1.45;
}

.icon-close {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  border: 1px solid var(--ed-line);
  background: var(--ed-card);
  color: var(--ed-text);
  font-size: 18px;
  cursor: pointer;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
  font-size: 13px;
  font-weight: 700;
  color: var(--ed-muted);
}

.field input,
.dir-select {
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
  height: 40px;
  padding: 0 10px;
  border-radius: 9px;
  border: 1px solid var(--ed-line);
  background: var(--ed-card);
  color: var(--ed-text);
  font-size: 14px;
  font-weight: 600;
}

.field-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 8px;
}

.btn-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.mini-btn {
  min-height: 34px;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid var(--ed-line);
  background: var(--ed-card);
  color: var(--ed-text);
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
}

.mini-btn.danger {
  color: var(--ed-danger);
}

.mini-btn.full {
  width: 100%;
}

.mini-btn.on {
  background: var(--ed-accent-soft);
  border-color: var(--ed-accent);
  color: var(--ed-accent);
}

.mini-btn:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}

.transform-drawer {
  padding: 10px 12px;
  gap: 6px;
}

.transform-drawer .field {
  gap: 3px;
  font-size: 12px;
}

.transform-drawer .field input {
  height: 34px;
  font-size: 13px;
}

.transform-drawer .mini-btn {
  min-height: 30px;
  font-size: 12px;
}

.transform-drawer .drawer-foot {
  padding-top: 4px;
}

.transform-drawer .drawer-foot .act-btn {
  min-height: 36px;
  font-size: 14px;
}

.bounds-card {
  padding: 6px 9px;
  border-radius: 9px;
  background: var(--ed-card);
  border: 1px solid var(--ed-line);
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.bounds-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.bounds-title {
  font-size: 12px;
  font-weight: 700;
  color: var(--ed-muted);
}

.quad-pill {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
}

.quad-pill.ok {
  background: rgba(16, 185, 129, 0.16);
  color: var(--ed-ok);
}

.quad-pill.warn {
  background: rgba(245, 158, 11, 0.2);
  color: var(--ed-warn);
}

.bounds-grid {
  display: flex;
  flex-direction: column;
  gap: 1px;
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--ed-text);
}

.drawer-warn {
  margin: 0;
  padding: 6px 9px;
  border-radius: 8px;
  background: rgba(245, 158, 11, 0.14);
  border: 1px solid rgba(245, 158, 11, 0.4);
  color: var(--ed-warn);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.35;
}

.pivot-bar {
  display: flex;
  align-items: center;
  gap: 6px;
}

.seg-group {
  flex: 1;
  display: grid;
  grid-template-columns: 1fr 1fr;
  padding: 2px;
  border-radius: 8px;
  background: var(--ed-card);
  border: 1px solid var(--ed-line);
}

.seg-btn {
  min-height: 28px;
  padding: 0 6px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--ed-muted);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}

.seg-btn.on {
  background: var(--ed-accent);
  color: var(--hmi-accent-text, #ffffff);
}

.ghost-toggle {
  min-height: 30px;
  padding: 0 9px;
  font-size: 12px;
  white-space: nowrap;
}

.step-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 4px;
}

.step-row.six {
  grid-template-columns: repeat(6, minmax(0, 1fr));
}

.step-btn {
  min-height: 26px;
  padding: 0 2px;
  border-radius: 6px;
  border: 1px solid var(--ed-line);
  background: var(--ed-card);
  color: var(--ed-text);
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}

.step-btn:hover {
  border-color: var(--ed-accent);
}

.yaw-slider {
  width: 100%;
  accent-color: var(--ed-accent);
  margin: 0;
}

.quick-tools {
  display: grid;
  grid-template-columns: 1fr 1fr auto;
  gap: 5px;
  padding-top: 2px;
}

.quick-tools .mini-btn {
  font-size: 12px;
  padding: 0 6px;
}

.check-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
}

.check-row input {
  width: 18px;
  height: 18px;
}

.layer-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.layer-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 10px;
  border-radius: 10px;
  background: var(--ed-card);
  border: 1px solid var(--ed-line);
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
}

.layer-item.highlight {
  border-color: rgba(245, 158, 11, 0.45);
}

.layer-item input {
  width: 18px;
  height: 18px;
}

.conn-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--ed-line);
}

.conn-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  font-weight: 700;
}

.conn-card {
  padding: 8px;
  border-radius: 10px;
  background: var(--ed-card);
  border: 1px solid var(--ed-line);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.conn-top {
  display: grid;
  grid-template-columns: 1fr 86px 40px;
  gap: 6px;
}

.conn-top input {
  height: 36px;
  padding: 0 8px;
  border-radius: 8px;
  border: 1px solid var(--ed-line);
  background: var(--ed-panel);
  color: var(--ed-text);
  font-size: 13px;
}

.conn-adv summary {
  font-size: 12px;
  color: var(--ed-muted);
  cursor: pointer;
}

.conn-adv-grid {
  margin-top: 6px;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
}

.conn-adv-grid input {
  height: 32px;
  padding: 0 8px;
  border-radius: 6px;
  border: 1px solid var(--ed-line);
  background: var(--ed-panel);
  color: var(--ed-text);
  font-size: 12px;
}

.drawer-foot {
  display: flex;
  gap: 8px;
  padding-top: 6px;
}

.drawer-foot .act-btn {
  flex: 1;
}

.modal-mask {
  position: absolute;
  inset: 0;
  background: rgba(6, 10, 19, 0.72);
  display: grid;
  place-items: center;
  z-index: 20;
  padding: 20px;
}

.modal-card {
  width: min(480px, 94%);
  padding: 22px 24px;
  border-radius: 16px;
  background: var(--ed-panel);
  border: 1px solid var(--ed-line);
  display: flex;
  flex-direction: column;
  gap: 14px;
  box-shadow: 0 18px 44px rgba(0, 0, 0, 0.45);
}

.modal-card h3 {
  margin: 0;
  font-size: 20px;
  font-weight: 800;
}

.modal-sub {
  margin: 0;
  font-size: 14px;
  color: var(--ed-muted);
  line-height: 1.5;
}

.type-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.modal-foot {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 4px;
}

.editor.touch-ui .act-btn {
  min-height: 44px;
  font-size: 15px;
}

.editor.touch-ui .rail {
  flex: 0 0 76px;
}

.editor.touch-ui .rail-btn {
  min-height: 44px;
}

.editor.touch-ui .fab-btn {
  width: 52px;
  height: 52px;
}
</style>
