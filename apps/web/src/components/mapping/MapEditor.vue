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
            type="button"
            class="rail-btn"
            data-testid="tool-pointer"
            :class="{ on: tool === 'pointer' && !pending }"
            @click="chooseTool('pointer')"
          >
            <span class="rail-ico">↖</span>
            <span class="rail-txt">浏览</span>
          </button>

          <button
            type="button"
            class="rail-btn"
            data-testid="tool-add-menu"
            :class="{ on: tool === 'place' || addPanelOpen }"
            @click="activatePlaceMode"
          >
            <span class="rail-ico">＋</span>
            <span class="rail-txt">{{ tool === 'place' && pending ? shortLabel(pending) : '画点' }}</span>
          </button>

          <button
            type="button"
            class="rail-btn"
            data-testid="tool-link"
            :class="{ on: tool === 'link' }"
            @click="chooseTool('link')"
          >
            <span class="rail-ico">⛓</span>
            <span class="rail-txt">连线</span>
          </button>

          <button
            type="button"
            class="rail-btn"
            data-testid="tool-area"
            :class="{ on: tool === 'area' || areaPanelOpen }"
            @click="activateAreaMode"
          >
            <span class="rail-ico">⬒</span>
            <span class="rail-txt">{{ tool === 'area' && pending ? shortLabel(pending) : '画区' }}</span>
          </button>

          <div class="rail-sep"></div>

          <button
            v-for="item in strokeTools"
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
            :disabled="(!selected || selected.readonly) && !selectedEdgeInfo"
            @click="removeSelectedOrEdge"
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
          @dblclick="onDblClick"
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
          <div v-if="tool === 'place' && pending" class="link-opts">
            <button
              type="button"
              class="chip-btn"
              data-testid="place-continuous-toggle"
              :class="{ on: placeContinuous }"
              @click="placeContinuous = !placeContinuous"
            >
              {{ placeContinuous ? '连续打点' : '单次打点' }}
            </button>
            <button
              type="button"
              class="chip-btn"
              data-testid="place-snap-toggle"
              :class="{ on: placeSnapAlign }"
              @click="placeSnapAlign = !placeSnapAlign; scheduleDraw()"
            >
              对齐吸附
            </button>
            <template v-if="pending === 'PathPoint'">
              <button
                type="button"
                class="chip-btn"
                data-testid="place-autolink-toggle"
                :class="{ on: placeAutoLink }"
                @click="placeAutoLink = !placeAutoLink; scheduleDraw()"
              >
                自动连线
              </button>
              <button
                v-if="placeAutoLink"
                type="button"
                class="chip-btn"
                :class="{ on: linkBidirectional }"
                @click="linkBidirectional = !linkBidirectional"
              >
                {{ linkBidirectional ? '双向' : '单向' }}
              </button>
              <button
                v-if="placeAutoLink"
                type="button"
                class="chip-btn"
                :class="{ on: linkCurveMode }"
                @click="linkCurveMode = !linkCurveMode; scheduleDraw()"
              >
                {{ linkCurveMode ? '弯道' : '直线' }}
              </button>
              <button
                v-if="placeAutoLink && placeChainFromUid"
                type="button"
                class="chip-btn"
                data-testid="place-break-chain"
                @click="placeChainFromUid = ''; scheduleDraw()"
              >
                断开链
              </button>
            </template>
            <button
              type="button"
              class="chip-btn"
              :class="{ on: addPanelOpen }"
              @click="addPanelOpen = !addPanelOpen"
            >
              类型
            </button>
            <button
              type="button"
              class="chip-btn"
              data-testid="place-done"
              @click="exitAuthoringMode"
            >
              完成
            </button>
          </div>
          <div v-else-if="tool === 'link'" class="link-opts">
            <button
              type="button"
              class="chip-btn"
              data-testid="link-bidirectional-toggle"
              :class="{ on: linkBidirectional }"
              @click="linkBidirectional = !linkBidirectional"
            >
              {{ linkBidirectional ? '双向' : '单向' }}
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
              type="button"
              class="chip-btn"
              :class="{ on: linkPosture === 'O' }"
              @click="linkPosture = 'O'"
            >
              任意 O
            </button>
            <button
              type="button"
              class="chip-btn"
              data-testid="link-curve-toggle"
              :class="{ on: linkCurveMode }"
              @click="linkCurveMode = !linkCurveMode; scheduleDraw()"
            >
              {{ linkCurveMode ? '弯道曲线' : '直线' }}
            </button>
            <button
              type="button"
              class="chip-btn"
              :class="{ on: linkChainMode }"
              @click="linkChainMode = !linkChainMode"
            >
              连续链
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
          <div v-else-if="tool === 'area' && pending" class="link-opts">
            <template v-if="isPolygonCapableGroup(pending)">
              <button
                type="button"
                class="chip-btn"
                data-testid="area-shape-rect"
                :class="{ on: areaDrawShape === 'rect' }"
                @click="setAreaDrawShape('rect')"
              >
                拖框矩形
              </button>
              <button
                type="button"
                class="chip-btn"
                data-testid="area-shape-polygon"
                :class="{ on: areaDrawShape === 'polygon' }"
                @click="setAreaDrawShape('polygon')"
              >
                多边形
              </button>
            </template>
            <template v-if="areaDrawShape === 'polygon' && areaPolyPoints.length">
              <button
                type="button"
                class="chip-btn"
                data-testid="area-poly-undo"
                @click="popPolygonVertex"
              >
                退一点
              </button>
              <button
                v-if="areaPolyPoints.length >= 3"
                type="button"
                class="chip-btn on"
                data-testid="area-poly-finish"
                @click="finishPolygonArea"
              >
                完成封闭({{ areaPolyPoints.length }})
              </button>
              <button
                type="button"
                class="chip-btn"
                @click="areaPolyPoints = []; scheduleDraw()"
              >
                清空点
              </button>
            </template>
            <button
              type="button"
              class="chip-btn"
              :class="{ on: placeContinuous }"
              @click="placeContinuous = !placeContinuous"
            >
              {{ placeContinuous ? '连续画区' : '单次画区' }}
            </button>
            <button
              type="button"
              class="chip-btn"
              :class="{ on: areaPanelOpen }"
              @click="areaPanelOpen = !areaPanelOpen"
            >
              类型
            </button>
            <button
              type="button"
              class="chip-btn"
              data-testid="area-done"
              @click="exitAuthoringMode"
            >
              完成
            </button>
          </div>
          <div v-else-if="sidePanel === 'transform'" class="link-opts">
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

        <!-- 底部浮动：画点对象选择器 -->
        <div v-if="addPanelOpen" class="float-bar add-bar" :class="{ shifted: drawerVisible }" data-testid="add-panel">
          <div class="bar-head">
            <span class="bar-label">选择点位 / 地标类型（选完可直接在画布连续点击）</span>
            <button type="button" class="bar-close" title="收起面板" @click="addPanelOpen = false">×</button>
          </div>
          <div class="add-group">
            <span class="bar-label">业务点位</span>
            <div class="add-chips">
              <button
                v-for="group in PLACE_GROUPS"
                :key="group"
                type="button"
                class="chip-btn"
                :data-testid="`add-${group}`"
                :class="{ on: tool === 'place' && pending === group }"
                @click="pickPlaceGroup(group)"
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
                :class="{ on: tool === 'place' && pending === group }"
                @click="pickPlaceGroup(group)"
              >
                {{ label(group) }}
              </button>
            </div>
          </div>
        </div>

        <!-- 底部浮动：画区域类型选择器 -->
        <div v-if="areaPanelOpen" class="float-bar add-bar" :class="{ shifted: drawerVisible }" data-testid="area-panel">
          <div class="bar-head">
            <span class="bar-label">选择区域类型（在画布上按住拖拽拉框，或切换多边形逐点描边）</span>
            <button type="button" class="bar-close" title="收起面板" @click="areaPanelOpen = false">×</button>
          </div>
          <div class="add-group">
            <span class="bar-label">常用安全 / 业务区</span>
            <div class="add-chips">
              <button
                v-for="group in EDITABLE_SAFETY_AREA_GROUPS"
                :key="group"
                type="button"
                class="chip-btn"
                :data-testid="`add-${group}`"
                :class="{ on: tool === 'area' && pending === group }"
                @click="pickAreaGroup(group)"
              >
                <span class="swatch-dot" :style="{ background: areaGroupColor(group) }"></span>
                {{ label(group) }}
              </button>
            </div>
          </div>
          <div class="add-group">
            <span class="bar-label">定位功能区</span>
            <div class="add-chips">
              <button
                v-for="group in ZONE_GROUPS"
                :key="group"
                type="button"
                class="chip-btn"
                :data-testid="`add-${group}`"
                :class="{ on: tool === 'area' && pending === group }"
                @click="pickAreaGroup(group)"
              >
                <span class="swatch-dot" style="background: #38bdf8"></span>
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
          <span v-if="craftSlotCount > 0" class="slot-stat" data-testid="editor-slot-count">
            <i class="slot-swatch"></i>库位 {{ craftSlotCount }}
          </span>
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
            <span>车端安全/业务区（{{ safetyAreaCount }}）</span>
          </label>
          <div v-if="presentSafetyAreaGroups.length" class="layer-sublist" data-testid="layer-safety-subgroups">
            <label
              v-for="item in presentSafetyAreaGroups"
              :key="`layer-sa-${item.group}`"
              class="layer-item sub"
            >
              <input
                type="checkbox"
                :data-testid="`layer-${item.group}`"
                :disabled="!showSafetyAreas"
                :checked="showSafetyAreas && layers[item.group] !== false"
                @change="toggleLayer(item.group, $event)"
              />
              <span class="swatch-dot" :style="{ background: areaGroupColor(item.group) }"></span>
              <span>{{ label(item.group) }}（{{ item.count }}）</span>
            </label>
          </div>
          <div v-if="allAreaObjects.length" class="layer-area-picker" data-testid="layer-area-list">
            <span class="bounds-title">地图区域直选（点击选中定位）</span>
            <div class="overlap-chips">
              <button
                v-for="areaObj in allAreaObjects"
                :key="areaObj.uid"
                type="button"
                class="chip-btn"
                :class="{ on: selectedId === areaObj.uid }"
                @click="selectAreaByUid(areaObj.uid, true)"
              >
                <span class="swatch-dot" :style="{ background: areaObj.kind === 'zone' ? '#38bdf8' : areaGroupColor(areaObj.group) }"></span>
                {{ label(areaObj.group) }}{{ areaObj.name ? ` · ${areaObj.name}` : '' }}
              </button>
            </div>
          </div>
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

        <!-- 路径连线 / 贝塞尔弯道属性面板 -->
        <section
          v-else-if="selectedEdgeInfo"
          class="drawer-body"
          data-testid="edge-property-panel"
        >
          <div class="drawer-head">
            <strong>
              连线 {{ selectedEdgeInfo.fromName }} {{ selectedEdgeInfo.hasReverse ? '⇄' : '→' }} {{ selectedEdgeInfo.toName }}
            </strong>
            <button type="button" class="icon-close" @click="selectedEdge = null; scheduleDraw()">×</button>
          </div>

          <div class="bounds-card">
            <div class="bounds-head">
              <span class="bounds-title">线型与长度</span>
              <span class="quad-pill ok">{{ selectedEdgeIsBezier ? '贝塞尔弯道' : '直线' }} · {{ selectedEdgeLengthText }}</span>
            </div>
          </div>

          <div class="field">
            <span>路径线型</span>
            <div class="seg-group">
              <button
                type="button"
                class="seg-btn"
                data-testid="edge-type-straight"
                :class="{ on: !selectedEdgeIsBezier }"
                @click="applyEdgePatch({ type: 0 })"
              >
                直线
              </button>
              <button
                type="button"
                class="seg-btn"
                data-testid="edge-type-bezier"
                :class="{ on: selectedEdgeIsBezier }"
                @click="applyEdgePatch({ type: 1 })"
              >
                贝塞尔弯道
              </button>
            </div>
          </div>

          <div class="field">
            <span>通行方向</span>
            <div class="seg-group">
              <button
                type="button"
                class="seg-btn"
                data-testid="edge-bidirectional-on"
                :class="{ on: selectedEdgeInfo.hasReverse }"
                @click="applyEdgePatch({ bidirectional: true })"
              >
                双向 ⇄
              </button>
              <button
                type="button"
                class="seg-btn"
                data-testid="edge-bidirectional-off"
                :class="{ on: !selectedEdgeInfo.hasReverse }"
                @click="applyEdgePatch({ bidirectional: false })"
              >
                单向 →
              </button>
            </div>
          </div>

          <button
            v-if="!selectedEdgeInfo.hasReverse"
            type="button"
            class="mini-btn full"
            data-testid="edge-reverse"
            @click="applyEdgePatch({ reverseDirection: true })"
          >
            ⇄ 反转单向箭头
          </button>

          <div class="field">
            <span>车辆行驶姿态</span>
            <div class="btn-row">
              <button
                type="button"
                class="mini-btn"
                :class="{ on: selectedEdgePostureDir === 'F' }"
                @click="applyEdgePatch({ postureDir: 'F' })"
              >
                前进 F
              </button>
              <button
                type="button"
                class="mini-btn"
                :class="{ on: selectedEdgePostureDir === 'B' }"
                @click="applyEdgePatch({ postureDir: 'B' })"
              >
                倒车 B
              </button>
              <button
                type="button"
                class="mini-btn"
                :class="{ on: selectedEdgePostureDir === 'O' }"
                @click="applyEdgePatch({ postureDir: 'O' })"
              >
                任意 O
              </button>
            </div>
          </div>

          <div v-if="selectedEdgeIsBezier" class="bounds-card" data-testid="edge-bezier-card">
            <div
              v-if="selectedEdgeTangency.start || selectedEdgeTangency.end"
              class="tangency-list"
              data-testid="edge-tangency-status"
            >
              <div v-if="selectedEdgeTangency.start" class="bounds-head">
                <span class="bounds-title">
                  {{ selectedEdgeTangency.start.nodeName }} 端（接 {{ selectedEdgeTangency.start.straightName }}）
                </span>
                <span
                  class="quad-pill"
                  :class="selectedEdgeTangency.start.isTangent ? 'ok' : 'warn'"
                >
                  {{
                    selectedEdgeTangency.start.isTangent
                      ? '已相切'
                      : `偏角 ${selectedEdgeTangency.start.angleDiffDeg.toFixed(1)}°`
                  }}
                </span>
              </div>
              <div v-if="selectedEdgeTangency.end" class="bounds-head">
                <span class="bounds-title">
                  {{ selectedEdgeTangency.end.nodeName }} 端（接 {{ selectedEdgeTangency.end.straightName }}）
                </span>
                <span
                  class="quad-pill"
                  :class="selectedEdgeTangency.end.isTangent ? 'ok' : 'warn'"
                >
                  {{
                    selectedEdgeTangency.end.isTangent
                      ? '已相切'
                      : `偏角 ${selectedEdgeTangency.end.angleDiffDeg.toFixed(1)}°`
                  }}
                </span>
              </div>
            </div>
            <p class="drawer-note">
              拖动主画布上的橙色 <strong>C1 / C2</strong> 圆柄可实时拉弯（靠近相邻直线延长线自动吸附相切；按住 Alt 自由微调；双向线自动同步对称弯道）。
            </p>
            <button
              v-if="selectedEdgeTangency.start || selectedEdgeTangency.end"
              type="button"
              class="mini-btn full"
              data-testid="edge-align-tangents"
              @click="applyEdgePatch({ alignTangents: true })"
            >
              自动对齐两端切线
            </button>
            <button
              type="button"
              class="mini-btn full"
              data-testid="edge-reset-curve"
              @click="applyEdgePatch({ resetCurve: true })"
            >
              重置默认平滑弧度
            </button>
          </div>

          <div class="drawer-foot">
            <button
              type="button"
              class="act-btn danger-btn"
              data-testid="edge-delete"
              @click="removeSelectedEdge"
            >
              删除连线
            </button>
            <button type="button" class="act-btn ghost" @click="selectedEdge = null; scheduleDraw()">
              关闭
            </button>
          </div>
        </section>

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

          <!-- 重叠区域一键切换条（解决多层区域叠放难选问题） -->
          <div
            v-if="overlappingAreas.length > 1"
            class="bounds-card"
            data-testid="overlap-switcher"
          >
            <div class="bounds-head">
              <span class="bounds-title">重叠区域切换（{{ overlappingAreas.length }}）</span>
              <span class="quad-pill ok">点击直切</span>
            </div>
            <div class="overlap-chips">
              <button
                v-for="ov in overlappingAreas"
                :key="ov.uid"
                type="button"
                class="chip-btn"
                :data-testid="`overlap-chip-${ov.uid}`"
                :class="{ on: selected.uid === ov.uid }"
                @click="selectAreaByUid(ov.uid)"
              >
                <span
                  class="swatch-dot"
                  :style="{ background: ov.kind === 'zone' ? '#38bdf8' : areaGroupColor(ov.group) }"
                ></span>
                {{ label(ov.group) }}{{ ov.name ? ` · ${ov.name}` : '' }}
              </button>
            </div>
          </div>

          <label class="field">
            <span>名称</span>
            <input data-testid="prop-name" v-model="draft.name" @input="onDraftNameEdited" />
          </label>
          <p v-if="selectedAreaNameWarning" class="drawer-warn" data-testid="area-name-warning">
            {{ selectedAreaNameWarning }}
          </p>

          <!-- 尺寸/顶点数快捷信息卡 -->
          <div v-if="selectedSizeSummary" class="bounds-card" data-testid="prop-size-summary">
            <div class="bounds-head">
              <span class="bounds-title">{{ selectedIsPolygon ? '多边形区域' : selectedIsLine ? '线段长度' : '区域尺寸' }}</span>
              <span class="quad-pill ok">{{ selectedSizeSummary }}</span>
            </div>
            <p v-if="selectedIsPolygon" class="drawer-note">
              拖蓝色顶点改形状 · 点边中点「+」插顶点 · 右键顶点删除
            </p>
          </div>

          <template v-if="!selectedIsPolygon">
            <div class="field-grid">
              <label class="field">
                <span>{{ selectedIsLine ? '起点 X' : selectedIsRectArea ? '角点1 X' : 'X (mm)' }}</span>
                <input data-testid="prop-x" v-model="draft.x" inputmode="decimal" />
              </label>
              <label class="field">
                <span>{{ selectedIsLine ? '起点 Y' : selectedIsRectArea ? '角点1 Y' : 'Y (mm)' }}</span>
                <input data-testid="prop-y" v-model="draft.y" inputmode="decimal" />
              </label>
            </div>

            <div v-if="selectedIsRectArea || selectedIsLine" class="field-grid">
              <label class="field">
                <span>{{ selectedIsLine ? '终点 X' : '角点2 X' }}</span>
                <input data-testid="prop-x2" v-model="draft.x2" inputmode="decimal" />
              </label>
              <label class="field">
                <span>{{ selectedIsLine ? '终点 Y' : '角点2 Y' }}</span>
                <input data-testid="prop-y2" v-model="draft.y2" inputmode="decimal" />
              </label>
            </div>
          </template>

          <!-- 区域专属参数（严格对齐车端 jarvis-fork 源码） -->
          <div
            v-if="selected.kind === 'safety-area' && selectedAreaSchema"
            class="bounds-card area-params-card"
            data-testid="area-params-section"
          >
            <div class="bounds-head">
              <span class="bounds-title">车端区域专属参数</span>
              <span class="quad-pill ok">{{ selected.group }}</span>
            </div>
            <p class="drawer-note">{{ selectedAreaSchema.description }}</p>

            <!-- 1) 限速区 VelLimitArea（vel + V<速度> 命名联动） -->
            <template v-if="selectedAreaSchema.nameCodec === 'vel'">
              <label class="field">
                <span>限速值 (mm/s)</span>
                <input
                  data-testid="prop-vel"
                  v-model="draft.vel"
                  inputmode="decimal"
                  placeholder="例如 500"
                  @input="onVelInputChanged"
                />
              </label>
              <div class="btn-row">
                <button type="button" class="mini-btn" @click="setQuickVel(300)">0.3 m/s</button>
                <button type="button" class="mini-btn" @click="setQuickVel(500)">0.5 m/s</button>
                <button type="button" class="mini-btn" @click="setQuickVel(800)">0.8 m/s</button>
                <button type="button" class="mini-btn" @click="setQuickVel(1000)">1.0 m/s</button>
              </div>
              <div v-if="velNameMismatchHint" class="area-sync-row">
                <span class="drawer-warn">{{ velNameMismatchHint }}</span>
                <button type="button" class="mini-btn" data-testid="vel-sync-name" @click="syncVelNameFromDraft">
                  同步为 V{{ Math.round(Number(draft.vel) || 500) }}
                </button>
              </div>
            </template>

            <!-- 2) 旧版避障区 AvoidArea（名称编码 #F #B #S） -->
            <template v-else-if="selectedAreaSchema.nameCodec === 'avoid-hash'">
              <div class="field-grid-3">
                <label class="field">
                  <span>前向 F (mm)</span>
                  <input
                    data-testid="area-avoid-f"
                    v-model="draft.avoidF"
                    inputmode="decimal"
                    placeholder="-300"
                    @input="syncAvoidHashToName"
                  />
                </label>
                <label class="field">
                  <span>后向 B (mm)</span>
                  <input
                    data-testid="area-avoid-b"
                    v-model="draft.avoidB"
                    inputmode="decimal"
                    placeholder="-200"
                    @input="syncAvoidHashToName"
                  />
                </label>
                <label class="field">
                  <span>侧向 S (mm)</span>
                  <input
                    data-testid="area-avoid-s"
                    v-model="draft.avoidS"
                    inputmode="decimal"
                    placeholder="-200"
                    @input="syncAvoidHashToName"
                  />
                </label>
              </div>
            </template>

            <!-- 3) IOArea / FrozenIOArea / VIOArea / Door（名称编码 业务名_IO号_电平） -->
            <template v-else-if="selectedAreaSchema.nameCodec === 'io-triple'">
              <div class="field-grid-3">
                <label class="field">
                  <span>业务标识</span>
                  <input
                    data-testid="area-io-label"
                    v-model="draft.ioLabel"
                    placeholder="door1"
                    @input="syncIoTripleToName"
                  />
                </label>
                <label class="field">
                  <span>IO 号 (1~32)</span>
                  <input
                    data-testid="area-io-channel"
                    v-model="draft.ioChannel"
                    inputmode="numeric"
                    placeholder="1"
                    @input="syncIoTripleToName"
                  />
                </label>
                <label class="field">
                  <span>电平</span>
                  <select
                    data-testid="area-io-level"
                    v-model="draft.ioLevel"
                    class="dir-select"
                    @change="syncIoTripleToName"
                  >
                    <option value="1">1 (高)</option>
                    <option value="0">0 (低)</option>
                  </select>
                </label>
              </div>
            </template>

            <!-- 4) 转盘区 TurntableArea（名称编码 角度整数） -->
            <template v-else-if="selectedAreaSchema.nameCodec === 'turntable-angle'">
              <label class="field">
                <span>转盘保持角度 (°)</span>
                <input
                  data-testid="area-turntable-angle"
                  v-model="draft.turntableAngle"
                  inputmode="decimal"
                  placeholder="90"
                  @input="syncTurntableToName"
                />
              </label>
              <div class="btn-row">
                <button type="button" class="mini-btn" @click="setQuickTurntable(0)">0°</button>
                <button type="button" class="mini-btn" @click="setQuickTurntable(90)">90°</button>
                <button type="button" class="mini-btn" @click="setQuickTurntable(-90)">-90°</button>
                <button type="button" class="mini-btn" @click="setQuickTurntable(180)">180°</button>
              </div>
            </template>

            <!-- 5) IOSheildArea 常用叉车避障 IO 快捷勾选 -->
            <div v-if="selected.group === 'IOSheildArea'" class="btn-row">
              <button
                v-for="opt in COMMON_FORKLIFT_IO_SHIELD_OPTIONS"
                :key="opt.value"
                type="button"
                class="mini-btn"
                :data-testid="`ioshield-toggle-${opt.value}`"
                :class="{ on: isIoShieldSelected(opt.value) }"
                @click="toggleIoShieldOption(opt.value)"
              >
                {{ opt.label }}
              </button>
            </div>

            <!-- 6) JSON 专属参数字段（AvoidFixArea / LaserShrinkArea / IOSheildArea / OutPalletArea / DetourArea / DevComArea） -->
            <template v-if="selectedAreaSchema.fields.length">
              <div v-if="selectedAreaSchema.presets?.length" class="btn-row">
                <button
                  v-for="preset in selectedAreaSchema.presets"
                  :key="preset.label"
                  type="button"
                  class="mini-btn"
                  @click="applyAreaPreset(preset.values)"
                >
                  {{ preset.label }}
                </button>
              </div>

              <div class="area-fields-grid">
                <template v-for="field in selectedAreaSchema.fields" :key="field.key">
                  <label
                    v-if="field.kind === 'boolean'"
                    class="check-row area-field-full"
                  >
                    <input
                      :data-testid="`area-param-${field.key}`"
                      type="checkbox"
                      :checked="Boolean(draft.areaParams[field.key])"
                      @change="draft.areaParams[field.key] = ($event.target as HTMLInputElement).checked"
                    />
                    <span>{{ field.label }}</span>
                  </label>
                  <label
                    v-else
                    class="field"
                    :class="{ 'area-field-full': field.kind === 'string' && selectedAreaSchema.fields.length <= 2 }"
                  >
                    <span>{{ field.label }}{{ field.unit ? ` (${field.unit})` : '' }}</span>
                    <input
                      :data-testid="`area-param-${field.key}`"
                      :value="String(draft.areaParams[field.key] ?? '')"
                      :inputmode="field.kind === 'string' ? 'text' : 'decimal'"
                      :placeholder="field.placeholder || String(field.defaultValue)"
                      @input="draft.areaParams[field.key] = ($event.target as HTMLInputElement).value"
                    />
                  </label>
                </template>
              </div>
            </template>
          </div>

          <template v-if="!selectedIsLine && !selectedIsRectArea && !selectedIsPolygon">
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

          <!-- 点位取/放货工艺配置（车端正式地图旁路存储，供语音自动展开完整工艺链） -->
          <div
            v-if="selected.kind === 'path' && props.mode === 'vehicle'"
            class="craft-section"
            data-testid="point-craft-section"
          >
            <div class="bounds-head">
              <span class="bounds-title">点位别名与取/放货工艺</span>
            </div>
            <label class="field">
              <span>点位别名（语音可直呼，多个用逗号分隔）</span>
              <input
                data-testid="prop-point-aliases"
                v-model="draft.aliasesText"
                placeholder="例如 叉车区一号库位点，一号库位"
              />
            </label>
            <label class="check-row">
              <input
                data-testid="prop-pick-enabled"
                type="checkbox"
                v-model="draft.pickEnabled"
                @change="onTogglePickEnabled"
              />
              <span>启用取货工艺</span>
            </label>
            <div v-if="draft.pickEnabled" class="craft-group" data-testid="prop-pick-group">
              <label class="field">
                <span>取货方式</span>
                <select data-testid="prop-pick-mode" v-model="draft.pickMode" class="dir-select">
                  <option value="blind">盲叉取货</option>
                  <option value="vision">栈板识别取货</option>
                </select>
              </label>
              <label class="field">
                <span>取货前置点（必填）</span>
                <select data-testid="prop-pick-approach" v-model="draft.pickApproach" class="dir-select">
                  <option value="">请选择前置点</option>
                  <option v-for="pt in otherPathPointNames" :key="`pick-ap-${pt}`" :value="pt">
                    {{ formatApproachOptionLabel(pt) }}
                  </option>
                </select>
              </label>
              <p v-if="approachHintInfo.hint" class="drawer-note" data-testid="prop-pick-approach-hint">
                {{ approachHintInfo.hint }}
              </p>
              <label v-if="draft.pickMode === 'vision'" class="field">
                <span>观察高度 (mm，必填)</span>
                <input
                  data-testid="prop-pick-observe-height"
                  v-model="draft.pickObserveHeight"
                  data-hmi-kb="numeric"
                  inputmode="numeric"
                  placeholder="例如 95"
                />
              </label>
              <div class="craft-grid">
                <label class="field">
                  <span>入叉高度 (mm，必填)</span>
                  <input
                    data-testid="prop-pick-entry-height"
                    v-model="draft.pickEntryHeight"
                    data-hmi-kb="numeric"
                    inputmode="numeric"
                    placeholder="例如 95"
                  />
                </label>
                <label class="field">
                  <span>取后抬升高度 (mm，必填)</span>
                  <input
                    data-testid="prop-pick-post-lift-height"
                    v-model="draft.pickPostLiftHeight"
                    data-hmi-kb="numeric"
                    inputmode="numeric"
                    placeholder="例如 180"
                  />
                </label>
              </div>
              <label v-if="draft.pickMode === 'blind'" class="field">
                <span>伸出距离 (mm，默认标定最大 {{ defaultMaxExtendMm }})</span>
                <input
                  data-testid="prop-pick-extend-pos"
                  v-model="draft.pickExtendPos"
                  data-hmi-kb="numeric"
                  inputmode="numeric"
                  :placeholder="`默认 ${defaultMaxExtendMm}（留空取最大）`"
                />
              </label>
            </div>

            <label class="check-row">
              <input
                data-testid="prop-place-enabled"
                type="checkbox"
                v-model="draft.placeEnabled"
                @change="onTogglePlaceEnabled"
              />
              <span>启用放货工艺</span>
            </label>
            <div v-if="draft.placeEnabled" class="craft-group" data-testid="prop-place-group">
              <label class="field">
                <span>放货前置点（必填）</span>
                <select data-testid="prop-place-approach" v-model="draft.placeApproach" class="dir-select">
                  <option value="">请选择前置点</option>
                  <option v-for="pt in otherPathPointNames" :key="`place-ap-${pt}`" :value="pt">
                    {{ formatApproachOptionLabel(pt) }}
                  </option>
                </select>
              </label>
              <p v-if="approachHintInfo.hint" class="drawer-note" data-testid="prop-place-approach-hint">
                {{ approachHintInfo.hint }}
              </p>
              <div class="craft-grid">
                <label class="field">
                  <span>放货前对位高度 (mm，必填)</span>
                  <input
                    data-testid="prop-place-pre-drop-height"
                    v-model="draft.placePreDropHeight"
                    data-hmi-kb="numeric"
                    inputmode="numeric"
                    placeholder="例如 180"
                  />
                </label>
                <label class="field">
                  <span>放货高度 (mm，必填)</span>
                  <input
                    data-testid="prop-place-drop-height"
                    v-model="draft.placeDropHeight"
                    data-hmi-kb="numeric"
                    inputmode="numeric"
                    placeholder="例如 95"
                  />
                </label>
              </div>
              <label class="field">
                <span>伸出距离 (mm，默认标定最大 {{ defaultMaxExtendMm }})</span>
                <input
                  data-testid="prop-place-extend-pos"
                  v-model="draft.placeExtendPos"
                  data-hmi-kb="numeric"
                  inputmode="numeric"
                  :placeholder="`默认 ${defaultMaxExtendMm}（留空取最大）`"
                />
              </label>
            </div>
            <p v-if="pointProfileError" class="modal-err" data-testid="prop-craft-error">{{ pointProfileError }}</p>
          </div>

          <div
            v-if="selected.kind === 'path' && selectedPointTangency.length"
            class="bounds-card"
            data-testid="point-tangency-card"
          >
            <div class="bounds-head">
              <span class="bounds-title">相切 / 共线检查</span>
            </div>
            <div
              v-for="chk in selectedPointTangency"
              :key="`${chk.kind}:${chk.junctionUid}:${chk.bezierOtherUid}:${chk.straightUid}`"
              class="tangency-item"
            >
              <div class="bounds-head">
                <span class="bounds-title">
                  {{
                    chk.kind === 'straight-mid'
                      ? `${chk.bezierOtherName}-${chk.junctionName}-${chk.straightName}`
                      : `${chk.bezierOtherName}-${chk.junctionName} → ${chk.straightName}`
                  }}
                </span>
                <span class="quad-pill" :class="chk.isTangent ? 'ok' : 'warn'">
                  {{
                    chk.isTangent
                      ? chk.kind === 'bezier'
                        ? '已相切'
                        : '已共线'
                      : chk.kind === 'straight-mid'
                        ? `折角 ${chk.angleDiffDeg.toFixed(1)}°`
                        : `偏角 ${chk.angleDiffDeg.toFixed(1)}°`
                  }}
                </span>
              </div>
              <button
                v-if="!chk.isTangent && chk.kind === 'bezier' && selected.uid === chk.straightUid"
                type="button"
                class="mini-btn full"
                data-testid="point-align-tangent"
                @click="alignSelectedPointToTangent(chk)"
              >
                对齐 {{ selected.name }} 到出弯切线
              </button>
              <button
                v-else-if="!chk.isTangent && chk.kind === 'bezier' && selected.uid === chk.junctionUid"
                type="button"
                class="mini-btn full"
                data-testid="point-align-edge-tangent"
                @click="alignJunctionBezierTangent(chk)"
              >
                对齐弯道 {{ chk.bezierOtherName }}-{{ chk.junctionName }} 切线
              </button>
              <button
                v-else-if="!chk.isTangent && chk.kind === 'straight-ext'"
                type="button"
                class="mini-btn full"
                data-testid="point-align-tangent"
                @click="alignSelectedPointToTangent(chk)"
              >
                对齐 {{ selected.name }} 到 {{ chk.bezierOtherName }}-{{ chk.junctionName }} 延长线
              </button>
              <button
                v-else-if="!chk.isTangent && chk.kind === 'straight-mid'"
                type="button"
                class="mini-btn full"
                data-testid="point-align-tangent"
                @click="alignSelectedPointToTangent(chk)"
              >
                对齐 {{ selected.name }} 到 {{ chk.bezierOtherName }}-{{ chk.straightName }} 连线
              </button>
            </div>
            <p class="drawer-note">
              拖动点位靠近虚线时自动吸附相切 / 共线（按住 Alt 可自由微调）。
            </p>
          </div>

          <!-- 路径点连接：默认简洁视图，可一键进入画布弯道/属性编辑 -->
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
                <button
                  type="button"
                  class="mini-btn"
                  title="在画布选中该连线调弯道/方向"
                  @click="focusEdgeFromSelected(conn.name)"
                >
                  调线
                </button>
                <button type="button" class="mini-btn danger" @click="draft.connections.splice(index, 1)">删</button>
              </div>
              <details class="conn-adv">
                <summary>高级参数（代价 / 贝塞尔）</summary>
                <div class="conn-adv-grid">
                  <input :data-testid="`conn-cost-${index}`" v-model="conn.cost" data-hmi-kb="decimal" placeholder="cost (mm)" />
                  <input :data-testid="`conn-posture-${index}`" v-model="conn.posture" data-hmi-kb="decimal" placeholder="posture" />
                  <input :data-testid="`conn-type-${index}`" v-model="conn.type" data-hmi-kb="numeric" placeholder="type (0直线/1曲线)" />
                  <input :data-testid="`conn-x1-${index}`" v-model="conn.x1" data-hmi-kb="decimal" placeholder="x1" />
                  <input :data-testid="`conn-y1-${index}`" v-model="conn.y1" data-hmi-kb="decimal" placeholder="y1" />
                  <input :data-testid="`conn-x2-${index}`" v-model="conn.x2" data-hmi-kb="decimal" placeholder="x2" />
                  <input :data-testid="`conn-y2-${index}`" v-model="conn.y2" data-hmi-kb="decimal" placeholder="y2" />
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
          <input data-testid="save-as-name" data-hmi-kb="ascii" v-model="saveAsName" placeholder="例如 warehouse-v2.json" @input="saveAsError = ''" />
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
        <h3>{{ reloadNeeds3d ? '当前 3D 地图坐标变换已保存' : '当前地图已保存' }}</h3>
        <p class="modal-sub">
          <template v-if="reloadNeeds3d">
            「{{ displayTitle }}」的平移/旋转变换已写入 project.json（已自动备份旧版本）。立即重载将通知 3D 定位重新载入点云地图，完成后需重新确认初始位姿。
          </template>
          <template v-else>
            「{{ displayTitle }}」是车辆正在使用的地图（已自动备份旧版本）。是否立即刷新车端缓存与全界面地图显示？
          </template>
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
            {{
              reloading
                ? reloadNeeds3d
                  ? '提交 3D 重载...'
                  : '重载中...'
                : reloadNeeds3d
                  ? '立即重载 3D 地图'
                  : '立即重载车端'
            }}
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
import {
  activateVehicleMap,
  getVehicleMapPointProfiles,
  saveVehicleMap,
  saveVehicleMapAs,
  saveVehicleMapPointProfiles,
  type PointCraftProfile
} from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'
import {
  describePointCraft,
  drawCanvasSlotLabel,
  drawCanvasSlotMarker,
  type PointCraftInfo
} from '@/utils/pointCraft'
import {
  EDITABLE_SAFETY_AREA_GROUPS,
  FEATURE_GROUPS,
  PLACE_GROUPS,
  ZONE_GROUPS,
  groupLabel,
  isLineGroup,
  isPolygonCapableGroup,
  type Pt,
  type Sem
} from '@/editor/umclObjects'
import {
  COMMON_FORKLIFT_IO_SHIELD_OPTIONS,
  createDefaultAreaParams,
  formatAvoidHashName,
  formatIoTripleName,
  getAreaSchema,
  parseAvoidHashName,
  parseIoTripleName,
  parseVelLimitFromName
} from '@/editor/areaSchemas'
import {
  ALL_ADD_GROUPS,
  DEFAULT_FIRST_QUADRANT_MARGIN_MM,
  MapEditorSession,
  applyRigidPoint,
  computeDefaultBezierControls,
  computeHullBounds,
  computeLineStraightenDeltaDeg,
  isBezierConn,
  isQuarterAngleDeg,
  normalizeAngleDeg,
  objectCenter,
  originRigidToPivotTransform,
  pivotTransformToOriginRigid,
  rotatePoint,
  snapPointToTangentRay,
  syncPolygonBounds,
  type EdgeRef,
  type PointTangencyCheck,
  type Rigid,
  type TangentRay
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
  saved: [
    payload: {
      projectId: string
      name: string
      reloaded?: boolean
      savedAs?: boolean
      loading3d?: boolean
      switchId?: string
      targetName?: string
      message?: string
    }
  ]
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
const pointProfiles = ref<Record<string, PointCraftProfile>>({})
const pointProfilesDirty = ref(false)
const pointProfileError = ref('')
let pointProfileLoadSeq = 0

const tool = ref<'pointer' | 'place' | 'link' | 'area' | 'eraser' | 'brush' | 'line' | 'box'>('pointer')
const toolbarOpen = ref(true)
const sidePanel = ref<'' | 'layers' | 'transform'>('')
const addPanelOpen = ref(false)
const areaPanelOpen = ref(false)
const pending = ref('')
const lastPlaceGroup = ref<string>('PathPoint')
const lastAreaGroup = ref<string>('ForbiddenArea')
const diameter = ref(600)
const layers = reactive<Record<string, boolean>>({})
const showSafetyAreas = ref(true)
const showGrid = ref(true)
const showVehicleOverlay = ref(false)
const selectedId = ref('')
const selectedEdge = ref<EdgeRef | null>(null)
const linkFromUid = ref('')
const linkBidirectional = ref(true)
const linkPosture = ref<'F' | 'B' | 'O'>('F')
const linkCurveMode = ref(false)
const linkChainMode = ref(true)
const placeContinuous = ref(true)
const placeAutoLink = ref(true)
const placeSnapAlign = ref(true)
const placeChainFromUid = ref('')
const areaDrawShape = ref<'rect' | 'polygon'>('rect')
const areaPolyPoints = ref<Pt[]>([])
const hoverPathUid = ref('')
const hoverEdge = ref<EdgeRef | null>(null)
const hoverHandleKind = ref('')
const snapGuides = ref<{
  x?: number
  y?: number
  refX?: Pt
  refY?: Pt
  tangentRay?: TangentRay
}>({})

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
const reloadNeeds3d = ref(false)
const reloading = ref(false)
const reloadError = ref('')
const editorTrackingSwitchId = ref('')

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
  vel: '',
  avoidF: '',
  avoidB: '',
  avoidS: '',
  ioLabel: '',
  ioChannel: '',
  ioLevel: '1' as '0' | '1',
  turntableAngle: '',
  areaParams: {} as Record<string, string | boolean>,
  pass: false,
  liftWarehouse: false,
  aliasesText: '',
  pickEnabled: false,
  pickMode: 'blind' as 'blind' | 'vision',
  pickApproach: '',
  pickObserveHeight: '',
  pickEntryHeight: '',
  pickExtendPos: '',
  pickPostLiftHeight: '',
  placeEnabled: false,
  placeApproach: '',
  placePreDropHeight: '',
  placeExtendPos: '',
  placeDropHeight: '',
  connections: [] as DraftConn[]
})

const BRUSH_PRESETS = [100, 300, 600, 1000]
const strokeTools = [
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
const allPathPointNames = computed(() => {
  void sessionTick.value
  const list = (session.value?.objects || [])
    .filter((o) => o.kind === 'path' && o.name.trim())
    .map((o) => o.name.trim())
  return Array.from(new Set(list)).sort((a, b) => a.localeCompare(b, 'zh-CN', { numeric: true }))
})
const otherPathPointNames = computed(() => {
  const cur = selected.value?.name?.trim() || ''
  return allPathPointNames.value.filter((n) => n !== cur)
})

function inferApproachInfoForPoint(targetName: string): {
  autoPoint: string
  neighbors: string[]
  neighborSet: Set<string>
  hint: string
} {
  const cleanTarget = targetName.trim()
  if (!cleanTarget || !session.value) {
    return { autoPoint: '', neighbors: [], neighborSet: new Set(), hint: '' }
  }
  const targetLow = cleanTarget.toLowerCase()
  const pathObjs = session.value.objects.filter((o) => o.kind === 'path' && o.name.trim())
  const incoming: string[] = []
  const incomingBack: string[] = []
  const outgoing: string[] = []

  for (const obj of pathObjs) {
    const uname = obj.name.trim()
    if (uname.toLowerCase() === targetLow) {
      for (const conn of obj.connections || []) {
        const dest = (conn.name || '').trim()
        if (dest && dest.toLowerCase() !== targetLow && !outgoing.includes(dest)) {
          outgoing.push(dest)
        }
      }
      continue
    }
    for (const conn of obj.connections || []) {
      const dest = (conn.name || '').trim()
      if (dest.toLowerCase() !== targetLow) continue
      if (!incoming.includes(uname)) incoming.push(uname)
      const dir = (conn.posture || '').split(':').pop()
      if (dir === 'B' && !incomingBack.includes(uname)) incomingBack.push(uname)
    }
  }

  const neighbors = Array.from(new Set([...incoming, ...outgoing]))
  const neighborSet = new Set(neighbors)
  let autoPoint = ''
  let hint = ''
  if (incoming.length === 1) {
    autoPoint = incoming[0]
    hint = `已按路网连线自动推荐唯一上游点「${autoPoint}」，可手动修改`
  } else if (incoming.length > 1 && incomingBack.length === 1) {
    autoPoint = incomingBack[0]
    hint = `已按倒车入库连线自动推荐「${autoPoint}」，也可改为其他相邻点`
  } else if (incoming.length === 0 && outgoing.length === 1) {
    autoPoint = outgoing[0]
    hint = `已按路网连线自动推荐唯一相邻点「${autoPoint}」，可手动修改`
  } else if (neighbors.length > 1) {
    hint = `检测到多个相邻点（${neighbors.slice(0, 4).join('、')}），请手动选择前置点`
  }
  return { autoPoint, neighbors, neighborSet, hint }
}

const approachHintInfo = computed(() => {
  void sessionTick.value
  if (!selected.value || selected.value.kind !== 'path') {
    return { autoPoint: '', neighbors: [] as string[], neighborSet: new Set<string>(), hint: '' }
  }
  return inferApproachInfoForPoint(selected.value.name)
})

const defaultMaxExtendMm = computed(() => {
  const maxDis = Number(robot.forkInfo?.fork_max_dis)
  if (Number.isFinite(maxDis) && maxDis > 0) return Math.round(maxDis)
  return 640
})

function onTogglePickEnabled() {
  if (!draft.pickEnabled) return
  if (!draft.pickApproach.trim() && approachHintInfo.value.autoPoint) {
    draft.pickApproach = approachHintInfo.value.autoPoint
  }
  if (!draft.pickExtendPos.trim()) {
    draft.pickExtendPos = String(defaultMaxExtendMm.value)
  }
}

function onTogglePlaceEnabled() {
  if (!draft.placeEnabled) return
  if (!draft.placeApproach.trim() && approachHintInfo.value.autoPoint) {
    draft.placeApproach = approachHintInfo.value.autoPoint
  }
  if (!draft.placeExtendPos.trim()) {
    draft.placeExtendPos = String(defaultMaxExtendMm.value)
  }
}
const selectedEdgeInfo = computed(() => {
  void sessionTick.value
  if (!selectedEdge.value || !session.value) return null
  return session.value.getPathEdge(selectedEdge.value.fromUid, selectedEdge.value.toUid)
})
const selectedEdgeIsBezier = computed(() =>
  selectedEdgeInfo.value ? isBezierConn(selectedEdgeInfo.value.conn) : false
)
const selectedEdgeTangency = computed(() => {
  void sessionTick.value
  if (!selectedEdgeInfo.value || !session.value || !isBezierConn(selectedEdgeInfo.value.conn)) {
    return { start: null, end: null }
  }
  return session.value.getBezierEdgeTangency(
    selectedEdgeInfo.value.fromUid,
    selectedEdgeInfo.value.toUid
  )
})
const selectedPointTangency = computed<PointTangencyCheck[]>(() => {
  void sessionTick.value
  if (!selected.value || selected.value.kind !== 'path' || !session.value) return []
  return session.value.getPointTangencyChecks(selected.value.uid)
})
const selectedAreaSchema = computed(() =>
  selected.value?.kind === 'safety-area' ? getAreaSchema(selected.value.group) : undefined
)
const selectedAreaNameWarning = computed(() => {
  void sessionTick.value
  const obj = selected.value
  const schema = selectedAreaSchema.value
  if (!obj || !schema?.requiresUniqueName || !session.value) return ''
  const nm = draft.name.trim()
  if (!nm) return '车端按区域名称索引此区域参数，名称为空将导致配置不生效！'
  const dup = session.value.objects.some(
    (o) => o.uid !== obj.uid && o.group === obj.group && o.name.trim() === nm
  )
  if (dup) return `同类型区域存在重名「${nm}」，车端可能无法正确匹配参数！`
  return ''
})
const velNameMismatchHint = computed(() => {
  if (selected.value?.group !== 'VelLimitArea') return ''
  const velNum = Number(draft.vel)
  if (!Number.isFinite(velNum) || velNum <= 0) return ''
  const parsed = parseVelLimitFromName(draft.name)
  if (parsed === Math.round(velNum)) return ''
  return `车端按名称 V<速度>（如 V${Math.round(velNum)}）生效限速`
})
const selectedEdgePostureDir = computed<'F' | 'B' | 'O'>(() => {
  const raw = selectedEdgeInfo.value?.conn.posture || ''
  const suf = raw.includes(':') ? raw.split(':').pop() : ''
  return suf === 'B' ? 'B' : suf === 'O' ? 'O' : 'F'
})
const selectedEdgeLengthText = computed(() => {
  const info = selectedEdgeInfo.value
  if (!info || !session.value) return ''
  const a = session.value.objects.find((o) => o.uid === info.fromUid)?.position
  const b = session.value.objects.find((o) => o.uid === info.toUid)?.position
  if (!a || !b) return ''
  return `${(Math.hypot(b.x - a.x, b.y - a.y) / 1000).toFixed(2)} m`
})
const selectedIsLine = computed(() => {
  const o = selected.value
  return !!o && (o.kind === 'feature-line' || (o.kind === 'safety-area' && !!o.start && !!o.end))
})
const selectedIsPolygon = computed(() => {
  const o = selected.value
  return !!o && o.kind === 'safety-area' && Array.isArray(o.polygon) && o.polygon.length >= 3
})
const selectedIsRectArea = computed(() => {
  const o = selected.value
  return (
    !!o &&
    (o.kind === 'zone' || (o.kind === 'safety-area' && !selectedIsLine.value && !selectedIsPolygon.value && !!o.min && !!o.max))
  )
})
const selectedSizeSummary = computed(() => {
  const o = selected.value
  if (!o) return ''
  if (o.start && o.end) {
    return `${(Math.hypot(o.end.x - o.start.x, o.end.y - o.start.y) / 1000).toFixed(2)} m`
  }
  if (o.polygon && o.polygon.length >= 3 && o.min && o.max) {
    const w = ((o.max.x - o.min.x) / 1000).toFixed(2)
    const h = ((o.max.y - o.min.y) / 1000).toFixed(2)
    return `${o.polygon.length} 顶点 · ${w}×${h} m`
  }
  if ((o.kind === 'zone' || o.kind === 'safety-area') && o.min && o.max) {
    const w = ((o.max.x - o.min.x) / 1000).toFixed(2)
    const h = ((o.max.y - o.min.y) / 1000).toFixed(2)
    return `${w} m × ${h} m`
  }
  return ''
})
const drawerVisible = computed(() => !!sidePanel.value || !!selected.value || !!selectedEdgeInfo.value)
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
const presentSafetyAreaGroups = computed(() => {
  void sessionTick.value
  const counts = new Map<string, number>()
  for (const o of session.value?.objects || []) {
    if (o.kind !== 'safety-area') continue
    counts.set(o.group, (counts.get(o.group) || 0) + 1)
  }
  return [...counts.entries()].map(([group, count]) => ({ group, count }))
})
const allAreaObjects = computed(() => {
  void sessionTick.value
  return (session.value?.objects || []).filter(
    (o) => !o.readonly && (o.kind === 'safety-area' || o.kind === 'zone')
  )
})
const overlappingAreas = computed(() => {
  void sessionTick.value
  if (!selected.value || !session.value) return []
  return session.value.getOverlappingAreas(selected.value.uid, visible)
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
const craftSlotCount = computed(() => {
  void sessionTick.value
  if (props.mode !== 'vehicle' || !session.value) return 0
  let count = 0
  for (const obj of session.value.objects) {
    if (obj.kind === 'path' && obj.name && describePointCraft(getPointProfile(obj.name)).isSlot) {
      count += 1
    }
  }
  return count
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
  if (tool.value === 'place' && pending.value) {
    if (isLineGroup(pending.value)) {
      return `画「${label(pending.value)}」：按住拖出线段 · 空格/右键拖画布`
    }
    if (pending.value === 'PathPoint' && placeAutoLink.value && placeChainFromUid.value) {
      const prev = session.value?.objects.find((o) => o.uid === placeChainFromUid.value)
      return `画路径点（接「${prev?.name || ''}」）：点放点 · 拖定朝向 · 右键断链`
    }
    return `画「${label(pending.value)}」：单击放点 · 按住拖出朝向 · Esc 结束`
  }
  if (tool.value === 'area' && pending.value) {
    if (isLineGroup(pending.value)) {
      return `画「${label(pending.value)}」：按住从起点拖到终点 · Esc 结束`
    }
    if (areaDrawShape.value === 'polygon' && isPolygonCapableGroup(pending.value)) {
      if (!areaPolyPoints.value.length) {
        return `多边形「${label(pending.value)}」：依次点击添加顶点（≥3点后点起点或按 Enter 封闭）`
      }
      return `多边形「${label(pending.value)}」：已选 ${areaPolyPoints.value.length} 点 · 点绿环/双击/Enter 封闭 · 右键退点`
    }
    return `画「${label(pending.value)}」：按住拖拽拉出矩形 · 空格/右键拖画布`
  }
  if (tool.value === 'link') {
    if (!linkFromUid.value) return '连线模式：点起点路径点（或直接点已有连线调弯道）'
    const fromObj = session.value?.objects.find((o) => o.uid === linkFromUid.value)
    return `起点「${fromObj?.name || '未命名'}」：点目标点连接/断开 · 右键或点空白取消`
  }
  if (tool.value === 'box') return '框删模式：拖动矩形区域以清除框内障碍点'
  if (tool.value === 'line') return '画墙模式：从起点拖到终点绘制直线障碍墙'
  if (selectedEdgeInfo.value && selectedEdgeIsBezier.value) {
    return `弯道编辑：拖橙色 C1/C2 圆柄调弧度 · Delete 删除`
  }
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
  if (spacePressed.value) return 'grab'
  if (sidePanel.value === 'transform') {
    if (straightenMode.value) return 'crosshair'
    if (transformCanvasMode.value === 'pan') return 'grab'
    if (transformHoverPart.value === 'rotate') return 'grab'
    if (transformHoverPart.value === 'move-x') return 'ew-resize'
    if (transformHoverPart.value === 'move-y') return 'ns-resize'
    if (transformHoverPart.value === 'move') return 'move'
    return 'grab'
  }
  if (tool.value === 'place' || tool.value === 'area' || tool.value === 'box' || tool.value === 'line') {
    return 'crosshair'
  }
  if (tool.value === 'link') {
    return hoverPathUid.value || hoverEdge.value || hoverHandleKind.value ? 'pointer' : 'crosshair'
  }
  if (hoverHandleKind.value === 'nw' || hoverHandleKind.value === 'se') return 'nwse-resize'
  if (hoverHandleKind.value === 'ne' || hoverHandleKind.value === 'sw') return 'nesw-resize'
  if (hoverHandleKind.value === 'n' || hoverHandleKind.value === 's') return 'ns-resize'
  if (hoverHandleKind.value === 'e' || hoverHandleKind.value === 'w') return 'ew-resize'
  if (hoverHandleKind.value) return 'grab'
  if (hoverEdge.value) return 'pointer'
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
  candidateUid?: string
  rightPan?: boolean
  placeYaw?: number
  placeHasYawDrag?: boolean
  rawPos?: Pt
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

function areaGroupColor(group: string): string {
  if (group === 'ForbiddenArea' || group === 'ForbiddenLine') return '#ef4444'
  if (group === 'VelLimitArea') return '#f59e0b'
  if (group === 'Door') return '#22c55e'
  if (group === 'LaserShrinkArea' || group === 'NoTaskArea') return '#a855f7'
  if (group === 'IOSheildArea' || group === 'IOArea' || group === 'FrozenIOArea' || group === 'VIOArea') return '#06b6d4'
  if (group === 'OutPalletArea') return '#10b981'
  if (group === 'DetourArea') return '#3b82f6'
  if (group === 'DevComArea' || group === 'TurntableArea') return '#ec4899'
  return '#ea580c'
}

function areaGroupFill(group: string, isSelected: boolean): string {
  const alpha = isSelected ? 0.22 : 0.12
  if (group === 'ForbiddenArea' || group === 'ForbiddenLine') return `rgba(239, 68, 68, ${alpha})`
  if (group === 'VelLimitArea') return `rgba(245, 158, 11, ${alpha})`
  if (group === 'Door') return `rgba(34, 197, 94, ${alpha})`
  if (group === 'LaserShrinkArea' || group === 'NoTaskArea') return `rgba(168, 85, 247, ${alpha})`
  if (group === 'IOSheildArea' || group === 'IOArea' || group === 'FrozenIOArea' || group === 'VIOArea') {
    return `rgba(6, 182, 212, ${alpha})`
  }
  if (group === 'OutPalletArea') return `rgba(16, 185, 129, ${alpha})`
  if (group === 'DetourArea') return `rgba(59, 130, 246, ${alpha})`
  if (group === 'DevComArea' || group === 'TurntableArea') return `rgba(236, 72, 153, ${alpha})`
  return `rgba(234, 88, 12, ${alpha})`
}

function chooseTool(id: 'pointer' | 'place' | 'link' | 'area' | 'eraser' | 'brush' | 'line' | 'box') {
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  tool.value = id
  if (id !== 'place' && id !== 'area') {
    pending.value = ''
    addPanelOpen.value = false
    areaPanelOpen.value = false
    areaPolyPoints.value = []
    placeChainFromUid.value = ''
    snapGuides.value = {}
  }
  if (id !== 'link') {
    linkFromUid.value = ''
    hoverPathUid.value = ''
  }
  if (id !== 'pointer' && id !== 'link') {
    selectedEdge.value = null
  }
  scheduleDraw()
}

function activatePlaceMode() {
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  if (tool.value === 'place' && pending.value) {
    addPanelOpen.value = !addPanelOpen.value
    scheduleDraw()
    return
  }
  tool.value = 'place'
  pending.value = lastPlaceGroup.value || 'PathPoint'
  addPanelOpen.value = true
  areaPanelOpen.value = false
  areaPolyPoints.value = []
  linkFromUid.value = ''
  selectedId.value = ''
  selectedEdge.value = null
  sidePanel.value = ''
  scheduleDraw()
}

function activateAreaMode() {
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  if (tool.value === 'area' && pending.value) {
    areaPanelOpen.value = !areaPanelOpen.value
    scheduleDraw()
    return
  }
  tool.value = 'area'
  pending.value = lastAreaGroup.value || 'ForbiddenArea'
  if (!isPolygonCapableGroup(pending.value)) {
    areaDrawShape.value = 'rect'
  }
  areaPanelOpen.value = true
  addPanelOpen.value = false
  areaPolyPoints.value = []
  linkFromUid.value = ''
  placeChainFromUid.value = ''
  selectedId.value = ''
  selectedEdge.value = null
  sidePanel.value = ''
  scheduleDraw()
}

function pickPlaceGroup(group: string) {
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  tool.value = 'place'
  pending.value = group
  lastPlaceGroup.value = group
  addPanelOpen.value = false
  areaPanelOpen.value = false
  areaPolyPoints.value = []
  placeChainFromUid.value = ''
  selectedId.value = ''
  selectedEdge.value = null
  scheduleDraw()
}

function pickAreaGroup(group: string) {
  if (sidePanel.value === 'transform') closeTransformPanel(true)
  tool.value = 'area'
  pending.value = group
  lastAreaGroup.value = group
  if (!isPolygonCapableGroup(group)) {
    areaDrawShape.value = 'rect'
  }
  areaPanelOpen.value = false
  addPanelOpen.value = false
  areaPolyPoints.value = []
  selectedId.value = ''
  selectedEdge.value = null
  scheduleDraw()
}

function setAreaDrawShape(shape: 'rect' | 'polygon') {
  areaDrawShape.value = shape
  areaPolyPoints.value = []
  scheduleDraw()
}

function popPolygonVertex() {
  if (!areaPolyPoints.value.length) return
  areaPolyPoints.value = areaPolyPoints.value.slice(0, -1)
  scheduleDraw()
}

function finishPolygonArea() {
  if (!session.value || !pending.value || areaPolyPoints.value.length < 3) return
  const uid = session.value.addPolygonObject(pending.value, areaPolyPoints.value)
  areaPolyPoints.value = []
  if (!uid) return
  bumpTick()
  const created = session.value.objects.find((o) => o.uid === uid)
  message.value = `已创建多边形${label(pending.value)}「${created?.name || ''}」`
  if (!placeContinuous.value) {
    selectedId.value = uid
    pending.value = ''
    tool.value = 'pointer'
    areaPanelOpen.value = false
    syncDraft()
  }
  scheduleDraw()
}

function exitAuthoringMode() {
  tool.value = 'pointer'
  pending.value = ''
  addPanelOpen.value = false
  areaPanelOpen.value = false
  areaPolyPoints.value = []
  placeChainFromUid.value = ''
  snapGuides.value = {}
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
  areaPanelOpen.value = false
  areaPolyPoints.value = []
  placeChainFromUid.value = ''
  selectedId.value = ''
  selectedEdge.value = null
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
  areaPanelOpen.value = false
  areaPolyPoints.value = []
  placeChainFromUid.value = ''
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
  for (const item of presentSafetyAreaGroups.value) layers[item.group] = visibleFlag
  showSafetyAreas.value = visibleFlag
  scheduleDraw()
}

function selectAreaByUid(uid: string, shouldLocate = false) {
  if (!session.value) return
  const target = session.value.objects.find((o) => o.uid === uid)
  if (!target || target.readonly) return
  if (target.kind === 'safety-area') {
    showSafetyAreas.value = true
    layers[target.group] = true
  } else if (target.kind === 'zone') {
    layers[target.group] = true
  }
  lastPick = uid
  selectedId.value = uid
  selectedEdge.value = null
  sidePanel.value = ''
  syncDraft()
  if (shouldLocate) {
    const center = objectCenter(target)
    view.cx = center.x
    view.cy = center.y
  }
  scheduleDraw()
}

function snapDiameter() {
  const step = stepMm.value
  diameter.value = Math.min(2000, Math.max(step, Math.round(diameter.value / step) * step))
}

function bumpTick() {
  sessionTick.value += 1
  if (session.value) {
    saveState.value = session.value.dirty || pointProfilesDirty.value ? 'unsaved' : 'saved'
  }
}

function findPointProfileKey(name: string): string | null {
  const clean = name.trim()
  if (!clean) return null
  if (Object.prototype.hasOwnProperty.call(pointProfiles.value, clean)) return clean
  const low = clean.toLowerCase()
  for (const k of Object.keys(pointProfiles.value)) {
    if (k.toLowerCase() === low) return k
  }
  return null
}

function getPointProfile(name: string): PointCraftProfile | undefined {
  const key = findPointProfileKey(name)
  return key ? pointProfiles.value[key] : undefined
}

function getPathPointCraft(obj: Sem): PointCraftInfo {
  if (obj.kind !== 'path' || props.mode !== 'vehicle' || !obj.name) {
    return describePointCraft(undefined)
  }
  return describePointCraft(getPointProfile(obj.name))
}

function formatObjectHover(obj: Sem): string {
  const craft = getPathPointCraft(obj)
  if (craft.isSlot) {
    return craft.firstAlias
      ? `${craft.fullLabel} ${obj.name}（${craft.firstAlias}）`
      : `${craft.fullLabel} ${obj.name}`
  }
  if (obj.kind === 'path' && craft.firstAlias) {
    return `${label(obj.group)} ${obj.name}（${craft.firstAlias}）`
  }
  return `${label(obj.group)} ${obj.name}`
}

function parseOptionalIntInput(raw: string, labelText: string): { ok: true; value: number | null } | { ok: false; error: string } {
  const trimmed = raw.trim()
  if (!trimmed) return { ok: true, value: null }
  const num = Number(trimmed)
  if (!Number.isFinite(num) || num < 0) {
    return { ok: false, error: `${labelText}必须是非负数字` }
  }
  return { ok: true, value: Math.round(num) }
}

function formatApproachOptionLabel(pt: string): string {
  const tags: string[] = []
  const al = getPointProfile(pt)?.aliases?.[0]
  if (al) tags.push(al)
  if (approachHintInfo.value.neighborSet.has(pt)) tags.push('路网相邻')
  return tags.length ? `${pt}（${tags.join('，')}）` : pt
}

function stripSpokenSuffix(raw: string): string {
  const s = raw.trim()
  if (s.endsWith('站点') && s.length > 2) return s.slice(0, -2)
  if (s.endsWith('点') && s.length > 1) return s.slice(0, -1)
  return s
}

function parseAliasesInput(raw: string): { ok: true; aliases: string[] } | { ok: false; error: string } {
  const parts = raw
    .split(/[,，、;；\n]+/)
    .map((s) => s.trim())
    .filter(Boolean)
  const out: string[] = []
  const seen = new Set<string>()
  for (const a of parts) {
    if (a.length > 40) return { ok: false, error: `点位别名「${a.slice(0, 12)}…」过长（最多 40 字）` }
    const norm = stripSpokenSuffix(a).toLowerCase()
    if (!norm || seen.has(norm)) continue
    seen.add(norm)
    out.push(a)
  }
  if (out.length > 10) return { ok: false, error: '单个点位最多配置 10 个别名' }
  return { ok: true, aliases: out }
}

function buildCleanedPointProfiles(): Record<string, PointCraftProfile> {
  const validSet = new Set(allPathPointNames.value.map((n) => n.toLowerCase()))
  const validByLower = new Map(allPathPointNames.value.map((n) => [n.toLowerCase(), n]))
  const out: Record<string, PointCraftProfile> = {}
  for (const [k, prof] of Object.entries(pointProfiles.value)) {
    const canonical = validByLower.get(k.toLowerCase())
    if (!canonical || !validSet.has(k.toLowerCase())) continue
    const hasAliases = Array.isArray(prof.aliases) && prof.aliases.length > 0
    if (!hasAliases && !prof.pick?.enabled && !prof.place?.enabled) continue
    out[canonical] = prof
  }
  return out
}

async function loadPointProfilesForMap(mapName: string) {
  const seq = ++pointProfileLoadSeq
  pointProfiles.value = {}
  pointProfilesDirty.value = false
  pointProfileError.value = ''
  if (props.mode !== 'vehicle' || !mapName) return
  try {
    const res = await getVehicleMapPointProfiles(mapName)
    if (seq !== pointProfileLoadSeq) return
    pointProfiles.value = res.points && typeof res.points === 'object' ? { ...res.points } : {}
    pointProfilesDirty.value = false
    syncDraft()
    scheduleDraw()
  } catch {
    if (seq !== pointProfileLoadSeq) return
    pointProfiles.value = {}
  }
}

function run(action: () => boolean | void | undefined) {
  action()
  bumpTick()
  syncDraft()
  scheduleDraw()
}

function visible(object: Sem) {
  if (object.kind === 'safety-area') return showSafetyAreas.value && layers[object.group] !== false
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
  if (
    drag &&
    (drag.kind === 'move' ||
      drag.kind === 'move-or-cycle' ||
      drag.kind === 'handle' ||
      drag.kind === 'yaw' ||
      drag.kind === 'bezier-c1' ||
      drag.kind === 'bezier-c2')
  ) {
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

function snapPlaceWorld(
  world: Pt
): { pt: Pt; xGuide?: number; yGuide?: number; refX?: Pt; refY?: Pt; tangentRay?: TangentRay } {
  if (!placeSnapAlign.value || !session.value) return { pt: world }
  const tolWorld = (touchUi.value ? 16 : 12) / view.scale

  // 若正在从贝塞尔弯道或前一段直线端点继续拉直线段，优先吸附到出弯切线 / 直线延长线
  if (
    tool.value === 'place' &&
    pending.value === 'PathPoint' &&
    placeAutoLink.value &&
    !linkCurveMode.value &&
    placeChainFromUid.value
  ) {
    const tangentRays = session.value.getTangentSnapRaysForNewPoint(placeChainFromUid.value)
    const snapped = snapPointToTangentRay(world, tangentRays, tolWorld)
    if (snapped) {
      let pt = { ...snapped.pt }
      let xGuide: number | undefined
      let yGuide: number | undefined
      let refX: Pt | undefined
      let refY: Pt | undefined
      // 射线为水平/竖直时，仍允许沿垂直方向对齐到其他已有路径点（例如画矩形走廊）
      if (Math.abs(snapped.ray.dir.y) < 1e-4) {
        let bestDx = tolWorld
        for (const obj of session.value.objects) {
          if (!visible(obj) || !obj.position || obj.uid === placeChainFromUid.value) continue
          if (obj.kind === 'zone' || obj.kind === 'safety-area' || obj.kind === 'raw') continue
          const dx = Math.abs(obj.position.x - pt.x)
          if (dx <= bestDx) {
            bestDx = dx
            xGuide = obj.position.x
            refX = obj.position
          }
        }
        if (xGuide !== undefined) pt.x = Math.round(xGuide)
      } else if (Math.abs(snapped.ray.dir.x) < 1e-4) {
        let bestDy = tolWorld
        for (const obj of session.value.objects) {
          if (!visible(obj) || !obj.position || obj.uid === placeChainFromUid.value) continue
          if (obj.kind === 'zone' || obj.kind === 'safety-area' || obj.kind === 'raw') continue
          const dy = Math.abs(obj.position.y - pt.y)
          if (dy <= bestDy) {
            bestDy = dy
            yGuide = obj.position.y
            refY = obj.position
          }
        }
        if (yGuide !== undefined) pt.y = Math.round(yGuide)
      }
      return { pt, xGuide, yGuide, refX, refY, tangentRay: snapped.ray }
    }
  }

  let bestDx = tolWorld
  let bestDy = tolWorld
  let snapX: number | undefined
  let snapY: number | undefined
  let refX: Pt | undefined
  let refY: Pt | undefined

  for (const obj of session.value.objects) {
    if (!visible(obj) || !obj.position) continue
    if (obj.kind === 'zone' || obj.kind === 'safety-area' || obj.kind === 'raw') continue
    const dx = Math.abs(obj.position.x - world.x)
    const dy = Math.abs(obj.position.y - world.y)
    if (dx <= bestDx) {
      bestDx = dx
      snapX = obj.position.x
      refX = obj.position
    }
    if (dy <= bestDy) {
      bestDy = dy
      snapY = obj.position.y
      refY = obj.position
    }
  }
  return {
    pt: { x: snapX ?? world.x, y: snapY ?? world.y },
    xGuide: snapX,
    yGuide: snapY,
    refX,
    refY
  }
}

function getSelectedEdgeBezierWorld(): { a: Pt; b: Pt; c1: Pt; c2: Pt } | null {
  const info = selectedEdgeInfo.value
  if (!info || !session.value || !isBezierConn(info.conn)) return null
  const a = session.value.objects.find((o) => o.uid === info.fromUid)?.position
  const b = session.value.objects.find((o) => o.uid === info.toUid)?.position
  if (!a || !b) return null
  return {
    a,
    b,
    c1: { x: a.x + (Number(info.conn.x1) || 0), y: a.y + (Number(info.conn.y1) || 0) },
    c2: { x: a.x + (Number(info.conn.x2) || 0), y: a.y + (Number(info.conn.y2) || 0) }
  }
}

function hitBezierHandle(world: Pt): '' | 'bezier-c1' | 'bezier-c2' {
  const bz = getSelectedEdgeBezierWorld()
  if (!bz) return ''
  const tol = (touchUi.value ? 24 : 15) / view.scale
  if (Math.hypot(world.x - bz.c1.x, world.y - bz.c1.y) <= tol) return 'bezier-c1'
  if (Math.hypot(world.x - bz.c2.x, world.y - bz.c2.y) <= tol) return 'bezier-c2'
  return ''
}

function yawHandleWorld(object: Sem): Pt | null {
  if (
    !object.position ||
    object.readonly ||
    object.kind === 'reflector' ||
    object.kind === 'pole' ||
    object.kind === 'zone' ||
    object.kind === 'safety-area' ||
    object.kind === 'feature-line'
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
  const bzHit = hitBezierHandle(world)
  if (bzHit) return bzHit

  const obj = selected.value
  if (!obj || obj.readonly) return ''
  const tol = (touchUi.value ? 22 : 14) / view.scale

  if ((obj.kind === 'feature-line' || obj.kind === 'safety-area') && obj.start && obj.end) {
    if (Math.hypot(world.x - obj.start.x, world.y - obj.start.y) <= tol) return 'start'
    if (Math.hypot(world.x - obj.end.x, world.y - obj.end.y) <= tol) return 'end'
  }
  if (obj.kind === 'safety-area' && obj.polygon && obj.polygon.length >= 3) {
    for (let i = 0; i < obj.polygon.length; i += 1) {
      const pt = obj.polygon[i]
      if (Math.hypot(world.x - pt.x, world.y - pt.y) <= tol) return `poly-v-${i}`
    }
    for (let i = 0; i < obj.polygon.length; i += 1) {
      const a = obj.polygon[i]
      const b = obj.polygon[(i + 1) % obj.polygon.length]
      const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }
      if (Math.hypot(world.x - mid.x, world.y - mid.y) <= tol * 0.85) return `poly-ins-${i}`
    }
  } else if ((obj.kind === 'zone' || obj.kind === 'safety-area') && obj.min && obj.max) {
    const midX = (obj.min.x + obj.max.x) / 2
    const midY = (obj.min.y + obj.max.y) / 2
    const handles: [string, Pt][] = [
      ['nw', { x: obj.min.x, y: obj.max.y }],
      ['ne', { x: obj.max.x, y: obj.max.y }],
      ['sw', { x: obj.min.x, y: obj.min.y }],
      ['se', { x: obj.max.x, y: obj.min.y }],
      ['n', { x: midX, y: obj.max.y }],
      ['s', { x: midX, y: obj.min.y }],
      ['w', { x: obj.min.x, y: midY }],
      ['e', { x: obj.max.x, y: midY }]
    ]
    for (const [id, pt] of handles) {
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

  // 通用：中键 / 空格键在任意模式下强制平移视口
  if (ev.button === 1 || spacePressed.value) {
    drag = { kind: 'pan', start: world, last: world, path: [world] }
    scheduleDraw()
    return
  }

  // 右键：若点中多边形顶点则删除该顶点；否则支持拖拽平移，单击右键用于断链/退点
  if (ev.button === 2) {
    if (tool.value === 'pointer' && selectedIsPolygon.value && selected.value?.polygon && selected.value.polygon.length > 3) {
      const h = hitHandle(world)
      if (h.startsWith('poly-v-')) {
        const idx = Number(h.slice(7))
        if (Number.isInteger(idx) && idx >= 0 && idx < selected.value.polygon.length) {
          const nextPoly = selected.value.polygon.filter((_, i) => i !== idx)
          session.value?.updateObject(selected.value.uid, { polygon: nextPoly })
          bumpTick()
          syncDraft()
          message.value = '已删除多边形顶点'
          scheduleDraw()
          return
        }
      }
    }
    drag = { kind: 'pan', start: world, last: world, path: [world], rightPan: true, moved: false }
    scheduleDraw()
    return
  }

  // 画点模式（支持连续打点、对齐吸附、按下拖出朝向、自动连线、特征线拖拽）
  if (tool.value === 'place' && pending.value) {
    if (isLineGroup(pending.value)) {
      drag = { kind: 'draw-line', start: world, last: world, path: [world] }
      scheduleDraw()
      return
    }
    const snapped = snapPlaceWorld(world)
    snapGuides.value = {
      x: snapped.xGuide,
      y: snapped.yGuide,
      refX: snapped.refX,
      refY: snapped.refY,
      tangentRay: snapped.tangentRay
    }
    drag = {
      kind: 'place-point',
      start: snapped.pt,
      last: snapped.pt,
      path: [snapped.pt],
      moved: false,
      placeYaw: 0,
      placeHasYawDrag: false
    }
    scheduleDraw()
    return
  }

  // 画区域模式（拖框矩形 / 多边形逐点描边 / 禁行线拖拽）
  if (tool.value === 'area' && pending.value) {
    if (isLineGroup(pending.value)) {
      drag = { kind: 'draw-line', start: world, last: world, path: [world] }
      scheduleDraw()
      return
    }
    if (areaDrawShape.value === 'polygon' && isPolygonCapableGroup(pending.value)) {
      const closeTol = (touchUi.value ? 24 : 16) / view.scale
      if (
        areaPolyPoints.value.length >= 3 &&
        Math.hypot(world.x - areaPolyPoints.value[0].x, world.y - areaPolyPoints.value[0].y) <= closeTol
      ) {
        finishPolygonArea()
        return
      }
      areaPolyPoints.value = areaPolyPoints.value.concat({ x: Math.round(world.x), y: Math.round(world.y) })
      scheduleDraw()
      return
    }
    drag = { kind: 'draw-rect', start: world, last: world, path: [world] }
    scheduleDraw()
    return
  }

  // 连线工具：支持拖拽贝塞尔手柄、点击路径点连/断线、点选已有连线、空白处点击清起点/拖拽平移
  if (tool.value === 'link') {
    const bzHit = hitBezierHandle(world)
    if (bzHit) {
      drag = { kind: bzHit, start: world, last: world, path: [world], moved: true }
      session.value?.beginObjectDrag()
      scheduleDraw()
      return
    }

    const linkTol = (touchUi.value ? 28 : 20) / view.scale
    const hit = session.value?.pickPathPoint(world, linkTol)
    if (!hit) {
      if (!linkFromUid.value) {
        const edgeHit = session.value?.pickPathEdge(world, (touchUi.value ? 18 : 12) / view.scale, visible)
        if (edgeHit) {
          selectedEdge.value = { fromUid: edgeHit.fromUid, toUid: edgeHit.toUid }
          selectedId.value = ''
          sidePanel.value = ''
          scheduleDraw()
          return
        }
      }
      drag = { kind: 'pan-or-clear-link', start: world, last: world, path: [world], moved: false }
      return
    }
    if (!linkFromUid.value) {
      linkFromUid.value = hit.uid
      selectedId.value = ''
      selectedEdge.value = null
      scheduleDraw()
      return
    }
    if (linkFromUid.value === hit.uid) {
      linkFromUid.value = ''
      scheduleDraw()
      return
    }
    const prevFrom = linkFromUid.value
    const res = session.value?.togglePathConnection(prevFrom, hit.uid, {
      bidirectional: linkBidirectional.value,
      postureDir: linkPosture.value,
      curve: linkCurveMode.value
    })
    if (res) {
      message.value = res.message
      if (res.ok) {
        bumpTick()
        if (res.action === 'added') {
          if (linkCurveMode.value) {
            selectedEdge.value = { fromUid: prevFrom, toUid: hit.uid }
          }
          linkFromUid.value = linkChainMode.value ? hit.uid : ''
        } else {
          if (
            selectedEdge.value &&
            ((selectedEdge.value.fromUid === prevFrom && selectedEdge.value.toUid === hit.uid) ||
              (selectedEdge.value.fromUid === hit.uid && selectedEdge.value.toUid === prevFrom))
          ) {
            selectedEdge.value = null
          }
          linkFromUid.value = ''
        }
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
    const handle = hitHandle(world)
    if (handle === 'bezier-c1' || handle === 'bezier-c2') {
      drag.kind = handle
      drag.moved = true
      session.value?.beginObjectDrag()
      scheduleDraw()
      return
    }
    if (handle === 'yaw') {
      drag.kind = 'yaw'
      session.value?.beginObjectDrag()
      scheduleDraw()
      return
    }
    if (handle.startsWith('poly-ins-') && selected.value?.polygon) {
      const idx = Number(handle.slice(9))
      if (Number.isInteger(idx) && idx >= 0 && idx < selected.value.polygon.length) {
        session.value?.beginObjectDrag()
        const a = selected.value.polygon[idx]
        const b = selected.value.polygon[(idx + 1) % selected.value.polygon.length]
        const mid = { x: Math.round((a.x + b.x) / 2), y: Math.round((a.y + b.y) / 2) }
        selected.value.polygon.splice(idx + 1, 0, mid)
        syncPolygonBounds(selected.value)
        drag.kind = 'handle'
        drag.handle = `poly-v-${idx + 1}`
        drag.moved = true
        syncDraft()
        scheduleDraw()
        return
      }
    }

    const allHits = session.value?.pickAll(world, pickTol, visible) || []
    const found = session.value?.pick(world, pickTol, lastPick, visible)
    if (handle && (!found || found.uid === selectedId.value)) {
      drag.kind = 'handle'
      drag.handle = handle
      session.value?.beginObjectDrag()
      scheduleDraw()
      return
    }

    // 点位优先于连线，连线优先于区域（保证点击路径点/充电桩绝不被边或区域抢走）
    const isFoundPoint =
      !!found &&
      found.kind !== 'zone' &&
      found.kind !== 'safety-area' &&
      found.kind !== 'feature-line'

    if (isFoundPoint && found) {
      lastPick = found.uid
      selectedId.value = found.uid
      selectedEdge.value = null
      sidePanel.value = ''
      drag.kind = 'move'
      drag.rawPos = found.position ? { ...found.position } : undefined
      session.value?.beginObjectDrag()
      syncDraft()
      scheduleDraw()
      return
    }

    const edgeHit = session.value?.pickPathEdge(world, (touchUi.value ? 18 : 11) / view.scale, visible)
    if (edgeHit) {
      lastPick = ''
      selectedId.value = ''
      selectedEdge.value = { fromUid: edgeHit.fromUid, toUid: edgeHit.toUid }
      sidePanel.value = ''
      drag = null
      scheduleDraw()
      return
    }

    if (found) {
      const areaHits = allHits.filter(
        (o) => o.kind === 'zone' || (o.kind === 'safety-area' && !(o.start && o.end))
      )
      const isArea =
        found.kind === 'zone' ||
        (found.kind === 'safety-area' && !(found.start && found.end))
      if (isArea && areaHits.length) {
        const selIdx = areaHits.findIndex((o) => o.uid === selectedId.value)
        if (selIdx >= 0) {
          if (areaHits.length > 1) {
            // 多个区域叠放且当前已选中其一：拖动仍移动当前区域，轻点松开则循环切换到下层区域
            const nextArea = areaHits[(selIdx + 1) % areaHits.length]
            drag = {
              kind: 'move-or-cycle',
              start: world,
              last: world,
              path: [world],
              candidateUid: nextArea.uid,
              moved: false
            }
            session.value?.beginObjectDrag()
            scheduleDraw()
            return
          }
          lastPick = selectedId.value
          drag.kind = 'move'
          session.value?.beginObjectDrag()
          syncDraft()
          scheduleDraw()
          return
        }
        // 防误拖保护：未选中的区域上拖拽优先平移画布，轻点松开才选中该区域
        drag = {
          kind: 'pan-or-select',
          start: world,
          last: world,
          path: [world],
          candidateUid: areaHits[0].uid,
          moved: false
        }
        scheduleDraw()
        return
      }
      lastPick = found.uid
      selectedId.value = found.uid
      selectedEdge.value = null
      sidePanel.value = ''
      drag.kind = 'move'
      session.value?.beginObjectDrag()
      syncDraft()
    } else {
      lastPick = ''
      drag = { kind: 'pan-or-deselect', start: world, last: world, path: [world], moved: false }
    }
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

  // 悬停反馈（无拖拽时）
  if (!drag && session.value) {
    if (tool.value === 'place' && pending.value && !isLineGroup(pending.value)) {
      const snapped = snapPlaceWorld(world)
      snapGuides.value = {
        x: snapped.xGuide,
        y: snapped.yGuide,
        refX: snapped.refX,
        refY: snapped.refY,
        tangentRay: snapped.tangentRay
      }
      hoverText.value = ''
      scheduleDraw()
      return
    }
    if (tool.value === 'area' && pending.value) {
      hoverText.value = ''
      scheduleDraw()
      return
    }
    if (tool.value === 'link') {
      const linkTol = (touchUi.value ? 28 : 20) / view.scale
      const hitPt = session.value.pickPathPoint(world, linkTol)
      const nextUid = hitPt?.uid || ''
      hoverPathUid.value = nextUid
      hoverHandleKind.value = hitBezierHandle(world)
      const eHit = !nextUid && !linkFromUid.value ? session.value.pickPathEdge(world, 12 / view.scale, visible) : null
      hoverEdge.value = eHit ? { fromUid: eHit.fromUid, toUid: eHit.toUid } : null
      hoverText.value = hitPt
        ? formatObjectHover(hitPt)
        : eHit
          ? `连线 ${eHit.fromName} → ${eHit.toName}`
          : ''
      scheduleDraw()
      return
    }
    if (tool.value === 'pointer') {
      const h = hitHandle(world)
      hoverHandleKind.value = h
      if (h) {
        hoverEdge.value = null
        hoverText.value =
          h === 'bezier-c1'
            ? '弯道控制点 C1'
            : h === 'bezier-c2'
              ? '弯道控制点 C2'
              : h.startsWith('poly-ins-')
                ? '点击插入顶点'
                : h.startsWith('poly-v-')
                  ? '拖动顶点 · 右键删除'
                  : ''
      } else {
        const allHits = session.value.pickAll(world, 14 / view.scale, visible)
        const found = allHits[0]
        const isPt = found && found.kind !== 'zone' && found.kind !== 'safety-area' && found.kind !== 'feature-line'
        if (isPt) {
          hoverEdge.value = null
          hoverText.value = formatObjectHover(found)
        } else {
          const eHit = session.value.pickPathEdge(world, 11 / view.scale, visible)
          if (eHit) {
            hoverEdge.value = { fromUid: eHit.fromUid, toUid: eHit.toUid }
            hoverText.value = `连线 ${eHit.fromName} ${eHit.hasReverse ? '⇄' : '→'} ${eHit.toName}（点击编辑）`
            scheduleDraw()
            return
          }
          if (hoverEdge.value) {
            hoverEdge.value = null
            scheduleDraw()
          }
          const areaHits = allHits.filter(
            (o) => o.kind === 'zone' || (o.kind === 'safety-area' && !(o.start && o.end))
          )
          if (areaHits.length > 1) {
            const active = areaHits.find((o) => o.uid === selectedId.value) || areaHits[0]
            hoverText.value = `${label(active.group)} ${active.name}（共 ${areaHits.length} 个重叠区域，再次点击切换）`
          } else {
            hoverText.value = found ? `${label(found.group)} ${found.name}` : ''
          }
        }
      }
    } else {
      hoverText.value = ''
      hoverEdge.value = null
      hoverHandleKind.value = ''
    }
    if (isStrokeTool.value) scheduleDraw()
    return
  }

  hoverText.value = ''
  if (!drag || !session.value) return

  // 修复：使用 clientX/clientY 增量替代在触屏下失效的 ev.movementX/Y
  const dxScreen = ev.clientX - lastScreen.x
  const dyScreen = ev.clientY - lastScreen.y
  lastScreen = { x: ev.clientX, y: ev.clientY }

  const totalDragPx = Math.hypot(ev.clientX - downScreen.x, ev.clientY - downScreen.y)
  if (
    (drag.kind === 'move' ||
      drag.kind === 'move-or-cycle' ||
      drag.kind === 'handle' ||
      drag.kind === 'yaw' ||
      drag.kind === 'pan-or-select' ||
      drag.kind === 'pan-or-deselect' ||
      drag.kind === 'pan-or-clear-link') &&
    !drag.moved
  ) {
    // 10 寸触屏 8px 拖拽启动死区：单击选中绝不误拖点位/区域
    if (totalDragPx < 8) {
      return
    }
    drag.moved = true
    drag.last = world
  }

  if (drag.kind === 'pan' && drag.rightPan && totalDragPx >= 6) {
    drag.moved = true
  }

  if (drag.kind === 'place-point') {
    const canOrient =
      pending.value === 'PathPoint' ||
      pending.value === 'GoalWithHeading' ||
      pending.value === 'Dock' ||
      pending.value === 'ChargingPoint'
    if (canOrient && totalDragPx >= 12) {
      drag.moved = true
      drag.placeHasYawDrag = true
      let deg = (Math.atan2(world.y - drag.start.y, world.x - drag.start.x) * 180) / Math.PI
      const snapped45 = Math.round(deg / 45) * 45
      if (Math.abs(deg - snapped45) <= 4) deg = snapped45
      drag.placeYaw = Math.round(deg * 10) / 10
    }
    drag.last = world
    scheduleDraw()
    return
  }

  if (drag.kind === 'draw-rect' || drag.kind === 'draw-line') {
    drag.last = world
    scheduleDraw()
    return
  }

  if ((drag.kind === 'bezier-c1' || drag.kind === 'bezier-c2') && selectedEdgeInfo.value) {
    const a = session.value.objects.find((o) => o.uid === selectedEdgeInfo.value!.fromUid)?.position
    if (a) {
      const conn = selectedEdgeInfo.value.conn
      const cur = {
        x1: Number(conn.x1) || 0,
        y1: Number(conn.y1) || 0,
        x2: Number(conn.x2) || 0,
        y2: Number(conn.y2) || 0
      }
      let handleWorld = world
      if (!ev.altKey) {
        const tolWorld = (touchUi.value ? 18 : 13) / view.scale
        const snapRays = session.value.getBezierHandleSnapRays(
          selectedEdgeInfo.value.fromUid,
          selectedEdgeInfo.value.toUid,
          drag.kind === 'bezier-c1' ? 'c1' : 'c2'
        )
        const snapped = snapPointToTangentRay(world, snapRays, tolWorld)
        if (snapped) handleWorld = snapped.pt
      }
      if (drag.kind === 'bezier-c1') {
        cur.x1 = Math.round(handleWorld.x - a.x)
        cur.y1 = Math.round(handleWorld.y - a.y)
      } else {
        cur.x2 = Math.round(handleWorld.x - a.x)
        cur.y2 = Math.round(handleWorld.y - a.y)
      }
      session.value.setPathEdgeBezierLive(
        selectedEdgeInfo.value.fromUid,
        selectedEdgeInfo.value.toUid,
        cur,
        true
      )
    }
    drag.last = world
    scheduleDraw()
    return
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

  if (
    drag.kind === 'pan' ||
    drag.kind === 'pointer' ||
    drag.kind === 'pan-or-select' ||
    drag.kind === 'pan-or-deselect' ||
    drag.kind === 'pan-or-clear-link'
  ) {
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
  } else if ((drag.kind === 'move' || drag.kind === 'move-or-cycle') && selected.value) {
    // 使用屏幕增量换算世界偏移，即便容器尺寸变化也不会产生坐标系跳变
    const dxWorld = dxScreen / view.scale
    const dyWorld = -dyScreen / view.scale
    if (selected.value.kind === 'path' && selected.value.position) {
      if (!drag.rawPos) drag.rawPos = { ...selected.value.position }
      drag.rawPos = { x: drag.rawPos.x + dxWorld, y: drag.rawPos.y + dyWorld }
      let nextPos: Pt = { x: Math.round(drag.rawPos.x), y: Math.round(drag.rawPos.y) }
      if (!ev.altKey) {
        const tolWorld = (touchUi.value ? 18 : 13) / view.scale
        const rays = session.value.getTangentSnapRaysForPoint(selected.value.uid)
        const snapped = snapPointToTangentRay(drag.rawPos, rays, tolWorld)
        if (snapped) nextPos = snapped.pt
      }
      session.value.setPathPointPositionLive(selected.value.uid, nextPos)
    } else {
      moveObject(selected.value, dxWorld, dyWorld)
    }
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

  // 右键无拖拽：用于断链 / 退点 / 取消起点
  if (current.kind === 'pan' && current.rightPan && !current.moved) {
    if (tool.value === 'area' && areaDrawShape.value === 'polygon' && areaPolyPoints.value.length) {
      popPolygonVertex()
    } else if (tool.value === 'place' && placeChainFromUid.value) {
      placeChainFromUid.value = ''
      message.value = '已断开连续连线，下一点将开启新路径段'
    } else if (tool.value === 'link' && linkFromUid.value) {
      linkFromUid.value = ''
    }
    scheduleDraw()
    return
  }

  if (current.kind === 'move-or-cycle') {
    if (current.moved) {
      if (session.value.endObjectDrag()) bumpTick()
    } else {
      session.value.endObjectDrag()
      if (current.candidateUid) {
        lastPick = current.candidateUid
        selectedId.value = current.candidateUid
        selectedEdge.value = null
        sidePanel.value = ''
        syncDraft()
      }
    }
    scheduleDraw()
    return
  }

  if (current.kind === 'pan-or-select') {
    if (!current.moved && current.candidateUid) {
      lastPick = current.candidateUid
      selectedId.value = current.candidateUid
      selectedEdge.value = null
      sidePanel.value = ''
      syncDraft()
    }
    scheduleDraw()
    return
  }

  if (current.kind === 'pan-or-deselect') {
    if (!current.moved) {
      selectedId.value = ''
      selectedEdge.value = null
    }
    scheduleDraw()
    return
  }

  if (current.kind === 'pan-or-clear-link') {
    if (!current.moved) {
      linkFromUid.value = ''
      selectedEdge.value = null
    }
    scheduleDraw()
    return
  }

  if (current.kind === 'place-point' && pending.value) {
    const yaw = current.placeHasYawDrag ? current.placeYaw || 0 : 0
    const uid = session.value.addObject(pending.value, current.start, { yaw })
    const created = session.value.objects.find((o) => o.uid === uid)
    let linkedNote = ''
    if (pending.value === 'PathPoint') {
      if (placeAutoLink.value && placeChainFromUid.value) {
        const linkRes = session.value.ensurePathConnection(placeChainFromUid.value, uid, {
          bidirectional: linkBidirectional.value,
          postureDir: linkPosture.value,
          curve: linkCurveMode.value
        })
        if (linkRes.added) linkedNote = `，${linkRes.message}`
      }
      placeChainFromUid.value = uid
    }
    bumpTick()
    message.value = `已添加${label(pending.value)}「${created?.name || ''}」${linkedNote}`
    if (!placeContinuous.value) {
      selectedId.value = uid
      pending.value = ''
      tool.value = 'pointer'
      addPanelOpen.value = false
      syncDraft()
    }
    scheduleDraw()
    return
  }

  if (current.kind === 'draw-rect' && pending.value) {
    const uid = session.value.addRectObject(pending.value, current.start, current.last)
    const created = session.value.objects.find((o) => o.uid === uid)
    bumpTick()
    if (created?.min && created?.max) {
      const w = ((created.max.x - created.min.x) / 1000).toFixed(2)
      const h = ((created.max.y - created.min.y) / 1000).toFixed(2)
      message.value = `已绘制${label(pending.value)}「${created.name}」（${w}m × ${h}m）`
    }
    if (!placeContinuous.value) {
      selectedId.value = uid
      pending.value = ''
      tool.value = 'pointer'
      areaPanelOpen.value = false
      syncDraft()
    }
    scheduleDraw()
    return
  }

  if (current.kind === 'draw-line' && pending.value) {
    const uid = session.value.addLineObject(pending.value, current.start, current.last)
    const created = session.value.objects.find((o) => o.uid === uid)
    bumpTick()
    message.value = `已绘制${label(pending.value)}「${created?.name || ''}」`
    if (!placeContinuous.value) {
      selectedId.value = uid
      pending.value = ''
      tool.value = 'pointer'
      addPanelOpen.value = false
      areaPanelOpen.value = false
      syncDraft()
    }
    scheduleDraw()
    return
  }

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
  } else if (
    current.kind === 'move' ||
    current.kind === 'handle' ||
    current.kind === 'yaw' ||
    current.kind === 'bezier-c1' ||
    current.kind === 'bezier-c2'
  ) {
    if (session.value.endObjectDrag()) bumpTick()
  }
  scheduleDraw()
}

function onDblClick() {
  if (tool.value === 'area' && areaDrawShape.value === 'polygon' && areaPolyPoints.value.length >= 3) {
    // 双击会先触发一次多余的 pointerdown 顶点，若与上一点重合则去掉重复点再封闭
    if (areaPolyPoints.value.length >= 4) {
      const a = areaPolyPoints.value[areaPolyPoints.value.length - 1]
      const b = areaPolyPoints.value[areaPolyPoints.value.length - 2]
      if (Math.hypot(a.x - b.x, a.y - b.y) <= 10 / view.scale) {
        areaPolyPoints.value = areaPolyPoints.value.slice(0, -1)
      }
    }
    finishPolygonArea()
  }
}

function onWheel(ev: WheelEvent) {
  zoomBy(ev.deltaY < 0 ? 1.15 : 1 / 1.15, ev.clientX, ev.clientY)
}

function onKey(ev: KeyboardEvent) {
  if ((ev.target as HTMLElement)?.tagName === 'INPUT' || (ev.target as HTMLElement)?.tagName === 'SELECT') return
  if (ev.code === 'Space') {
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
  if (ev.key === 'Escape') {
    ev.preventDefault()
    if (areaPolyPoints.value.length) {
      areaPolyPoints.value = []
      scheduleDraw()
    } else if (linkFromUid.value) {
      linkFromUid.value = ''
      scheduleDraw()
    } else if (tool.value === 'place' || tool.value === 'area') {
      exitAuthoringMode()
    } else if (selectedEdge.value || selectedId.value) {
      selectedEdge.value = null
      selectedId.value = ''
      scheduleDraw()
    }
    return
  }
  if (ev.key === 'Enter' && tool.value === 'area' && areaDrawShape.value === 'polygon' && areaPolyPoints.value.length >= 3) {
    ev.preventDefault()
    finishPolygonArea()
    return
  }
  if (ev.key === 'Delete' || ev.key === 'Backspace') {
    if (tool.value === 'area' && areaDrawShape.value === 'polygon' && areaPolyPoints.value.length) {
      ev.preventDefault()
      popPolygonVertex()
      return
    }
    removeSelectedOrEdge()
  }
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
  if (object.polygon && object.polygon.length >= 3) {
    object.polygon = object.polygon.map((pt) => ({ x: pt.x + dx, y: pt.y + dy }))
    syncPolygonBounds(object)
    return
  }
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
  if ((object.kind === 'feature-line' || object.kind === 'safety-area') && object.start && object.end) {
    if (handle === 'start') object.start = { ...world }
    else if (handle === 'end') object.end = { ...world }
    if (object.kind === 'safety-area') {
      object.position = {
        x: (object.start.x + object.end.x) / 2,
        y: (object.start.y + object.end.y) / 2
      }
    }
    return
  }
  if (object.kind === 'safety-area' && object.polygon && handle.startsWith('poly-v-')) {
    const idx = Number(handle.slice(7))
    if (Number.isInteger(idx) && idx >= 0 && idx < object.polygon.length) {
      object.polygon[idx] = { x: Math.round(world.x), y: Math.round(world.y) }
      syncPolygonBounds(object)
    }
    return
  }
  if ((object.kind === 'zone' || object.kind === 'safety-area') && object.min && object.max) {
    const x1 = handle.includes('w') ? world.x : object.min.x
    const x2 = handle.includes('e') ? world.x : object.max.x
    const y1 = handle.includes('s') ? world.y : object.min.y
    const y2 = handle.includes('n') ? world.y : object.max.y
    object.min = { x: Math.min(x1, x2), y: Math.min(y1, y2) }
    object.max = { x: Math.max(x1, x2), y: Math.max(y1, y2) }
    if (object.kind === 'safety-area') {
      object.position = {
        x: (object.min.x + object.max.x) / 2,
        y: (object.min.y + object.max.y) / 2
      }
    }
  }
}

function syncDraft() {
  const object = selected.value
  if (!object) return
  draft.name = object.name
  const pos = object.start || object.min || object.position || { x: 0, y: 0 }
  draft.x = String(Math.round(pos.x))
  draft.y = String(Math.round(pos.y))
  draft.yaw = String(Math.round((object.yaw || 0) * 100) / 100)
  const p2 = object.end || object.max
  draft.x2 = p2 ? String(Math.round(p2.x)) : ''
  draft.y2 = p2 ? String(Math.round(p2.y)) : ''
  draft.vel = object.vel !== undefined ? String(Math.round(object.vel)) : ''
  const schema = object.kind === 'safety-area' ? getAreaSchema(object.group) : undefined
  if (schema?.nameCodec === 'vel' && !draft.vel) {
    const parsedVel = parseVelLimitFromName(object.name)
    if (parsedVel !== undefined) draft.vel = String(parsedVel)
  }
  const avoidParts = parseAvoidHashName(object.name)
  draft.avoidF = avoidParts.front
  draft.avoidB = avoidParts.back
  draft.avoidS = avoidParts.side
  const ioParts = parseIoTripleName(object.name)
  draft.ioLabel = ioParts.label
  draft.ioChannel = ioParts.channel
  draft.ioLevel = ioParts.level
  draft.turntableAngle = schema?.nameCodec === 'turntable-angle' ? object.name.trim() : ''

  const nextParams: Record<string, string | boolean> = {}
  if (schema?.fields.length) {
    const defaults = createDefaultAreaParams(object.group) || {}
    for (const field of schema.fields) {
      const raw = object.areaParams?.[field.key] ?? defaults[field.key] ?? field.defaultValue
      nextParams[field.key] = field.kind === 'boolean' ? Boolean(raw) : String(raw ?? '')
    }
  }
  draft.areaParams = nextParams
  draft.pass = !!object.allowPassingThrough
  draft.liftWarehouse = !!object.liftWarehouse
  pointProfileError.value = ''
  if (object.kind === 'path') {
    const prof = getPointProfile(object.name)
    draft.aliasesText = Array.isArray(prof?.aliases) ? prof.aliases.join('，') : ''
    draft.pickEnabled = !!prof?.pick?.enabled
    draft.pickMode = prof?.pick?.mode === 'vision' ? 'vision' : 'blind'
    draft.pickApproach = prof?.pick?.approach_point || ''
    draft.pickObserveHeight = prof?.pick?.observe_height != null ? String(prof.pick.observe_height) : ''
    draft.pickEntryHeight = prof?.pick?.entry_height != null ? String(prof.pick.entry_height) : ''
    draft.pickExtendPos =
      prof?.pick?.extend_pos != null
        ? String(prof.pick.extend_pos)
        : prof?.pick?.enabled
          ? String(defaultMaxExtendMm.value)
          : ''
    draft.pickPostLiftHeight = prof?.pick?.post_lift_height != null ? String(prof.pick.post_lift_height) : ''
    draft.placeEnabled = !!prof?.place?.enabled
    draft.placeApproach = prof?.place?.approach_point || ''
    draft.placePreDropHeight = prof?.place?.pre_drop_height != null ? String(prof.place.pre_drop_height) : ''
    draft.placeExtendPos =
      prof?.place?.extend_pos != null
        ? String(prof.place.extend_pos)
        : prof?.place?.enabled
          ? String(defaultMaxExtendMm.value)
          : ''
    draft.placeDropHeight = prof?.place?.drop_height != null ? String(prof.place.drop_height) : ''
  } else {
    draft.aliasesText = ''
    draft.pickEnabled = false
    draft.placeEnabled = false
  }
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

function setQuickVel(vel: number) {
  draft.vel = String(vel)
  if (!draft.name.trim() || /^V\d+$/i.test(draft.name.trim())) {
    draft.name = `V${Math.round(vel)}`
  }
  applyProps()
}

function onVelInputChanged() {
  const v = Number(draft.vel)
  if (!Number.isFinite(v) || v <= 0) return
  if (!draft.name.trim() || /^V\d+$/i.test(draft.name.trim())) {
    draft.name = `V${Math.round(v)}`
  }
}

function syncVelNameFromDraft() {
  const v = Number(draft.vel)
  if (!Number.isFinite(v) || v <= 0) return
  draft.name = `V${Math.round(v)}`
  applyProps()
}

function syncAvoidHashToName() {
  const next = formatAvoidHashName({
    front: draft.avoidF,
    back: draft.avoidB,
    side: draft.avoidS
  })
  if (next) draft.name = next
}

function syncIoTripleToName() {
  draft.name = formatIoTripleName({
    label: draft.ioLabel,
    channel: draft.ioChannel,
    level: draft.ioLevel
  })
}

function syncTurntableToName() {
  draft.name = draft.turntableAngle.trim()
}

function setQuickTurntable(deg: number) {
  draft.turntableAngle = String(deg)
  draft.name = String(deg)
  applyProps()
}

function onDraftNameEdited() {
  const schema = selectedAreaSchema.value
  if (!schema) return
  if (schema.nameCodec === 'vel') {
    const parsedVel = parseVelLimitFromName(draft.name)
    if (parsedVel !== undefined) draft.vel = String(parsedVel)
  } else if (schema.nameCodec === 'avoid-hash') {
    const p = parseAvoidHashName(draft.name)
    draft.avoidF = p.front
    draft.avoidB = p.back
    draft.avoidS = p.side
  } else if (schema.nameCodec === 'io-triple') {
    const p = parseIoTripleName(draft.name)
    draft.ioLabel = p.label
    draft.ioChannel = p.channel
    draft.ioLevel = p.level
  } else if (schema.nameCodec === 'turntable-angle') {
    draft.turntableAngle = draft.name.trim()
  }
}

function isIoShieldSelected(value: string): boolean {
  return ['io_number_1', 'io_number_2', 'io_number_3', 'io_number_4'].some(
    (k) => String(draft.areaParams[k] || '').trim() === value
  )
}

function toggleIoShieldOption(value: string) {
  const keys = ['io_number_1', 'io_number_2', 'io_number_3', 'io_number_4']
  const existingKey = keys.find((k) => String(draft.areaParams[k] || '').trim() === value)
  if (existingKey) {
    draft.areaParams[existingKey] = ''
    return
  }
  const emptyKey = keys.find((k) => !String(draft.areaParams[k] || '').trim())
  if (emptyKey) {
    draft.areaParams[emptyKey] = value
  } else {
    draft.areaParams[keys[keys.length - 1]] = value
  }
}

function applyAreaPreset(values: Record<string, number | boolean | string>) {
  const schema = selectedAreaSchema.value
  if (!schema) return
  for (const field of schema.fields) {
    if (field.key in values) {
      const val = values[field.key]
      draft.areaParams[field.key] = field.kind === 'boolean' ? Boolean(val) : String(val)
    }
  }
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
  selectedId.value = ''
  selectedEdge.value = null
  scheduleDraw()
}

function focusEdgeFromSelected(targetName: string) {
  if (!selected.value || !session.value || !targetName.trim()) return
  const target = session.value.objects.find((o) => o.kind === 'path' && o.name === targetName.trim())
  if (!target) {
    message.value = `找不到路径点「${targetName}」`
    return
  }
  const edge = session.value.getPathEdge(selected.value.uid, target.uid)
  if (!edge) {
    message.value = '请先点击「更新属性」保存该手动连接'
    return
  }
  selectedId.value = ''
  selectedEdge.value = { fromUid: edge.fromUid, toUid: edge.toUid }
  scheduleDraw()
}

function applyEdgePatch(patch: Parameters<MapEditorSession['updatePathEdge']>[2]) {
  if (!selectedEdge.value || !session.value) return
  const res = session.value.updatePathEdge(selectedEdge.value.fromUid, selectedEdge.value.toUid, patch)
  if (!res.ok) {
    if (res.message) message.value = res.message
    return
  }
  if (res.edge) selectedEdge.value = res.edge
  if (res.message) message.value = res.message
  bumpTick()
  scheduleDraw()
}

function alignSelectedPointToTangent(chk: PointTangencyCheck) {
  if (!selected.value || !session.value) return
  const res = session.value.alignPointToTangent(
    selected.value.uid,
    chk.junctionUid,
    chk.bezierOtherUid,
    chk.kind
  )
  if (res.message) message.value = res.message
  if (res.ok) {
    bumpTick()
    syncDraft()
    scheduleDraw()
  }
}

function alignJunctionBezierTangent(chk: PointTangencyCheck) {
  if (!session.value) return
  const fwd = session.value.getPathEdge(chk.bezierOtherUid, chk.junctionUid)
  const fromUid = fwd ? chk.bezierOtherUid : chk.junctionUid
  const toUid = fwd ? chk.junctionUid : chk.bezierOtherUid
  const res = session.value.updatePathEdge(fromUid, toUid, { alignTangents: true })
  if (res.message) message.value = res.message
  if (res.ok) {
    bumpTick()
    syncDraft()
    scheduleDraw()
  }
}

function removeSelectedEdge() {
  if (!selectedEdge.value || !session.value) return
  const info = selectedEdgeInfo.value
  const ok = session.value.removePathEdge(selectedEdge.value.fromUid, selectedEdge.value.toUid, true)
  if (ok) {
    selectedEdge.value = null
    bumpTick()
    if (info) message.value = `已删除连线 ${info.fromName} ${info.hasReverse ? '⇄' : '→'} ${info.toName}`
    scheduleDraw()
  }
}

function removeSelectedOrEdge() {
  if (selectedEdgeInfo.value) {
    removeSelectedEdge()
    return
  }
  removeSelected()
}

function applyProps() {
  const object = selected.value
  if (!object || !session.value || object.readonly) return
  const patch: Partial<Sem> = { name: draft.name.trim() }

  if (object.group === 'VelLimitArea' && draft.vel.trim() !== '') {
    const v = Number(draft.vel)
    if (Number.isFinite(v) && v > 0) patch.vel = Math.round(v)
  }

  const areaSchema = object.kind === 'safety-area' ? getAreaSchema(object.group) : undefined
  if (areaSchema && areaSchema.fields.length) {
    const parsedParams: Record<string, number | boolean | string> = {}
    for (const field of areaSchema.fields) {
      const raw = draft.areaParams[field.key]
      if (field.kind === 'boolean') {
        parsedParams[field.key] = Boolean(raw)
      } else if (field.kind === 'int' || field.kind === 'number') {
        const trimmed = String(raw ?? '').trim()
        const n = Number(trimmed)
        if (trimmed === '' || !Number.isFinite(n)) {
          parsedParams[field.key] = field.defaultValue
        } else {
          let clamped = field.kind === 'int' ? Math.round(n) : n
          if (field.min !== undefined) clamped = Math.max(field.min, clamped)
          if (field.max !== undefined) clamped = Math.min(field.max, clamped)
          parsedParams[field.key] = clamped
        }
      } else {
        parsedParams[field.key] = String(raw ?? '').trim()
      }
    }
    patch.areaParams = parsedParams
  }

  if (object.kind === 'safety-area' && object.polygon && object.polygon.length >= 3) {
    // 多边形区域直接改名称/限速，顶点通过画布拖拽维护
  } else if ((object.kind === 'feature-line' || object.kind === 'safety-area') && object.start && object.end) {
    const x = Number(draft.x)
    const y = Number(draft.y)
    const x2 = Number(draft.x2)
    const y2 = Number(draft.y2)
    if (!Number.isFinite(x) || !Number.isFinite(y)) return
    patch.start = { x, y }
    patch.end =
      Number.isFinite(x2) && Number.isFinite(y2)
        ? { x: x2, y: y2 }
        : { x: object.end.x + (x - object.start.x), y: object.end.y + (y - object.start.y) }
  } else if (object.kind === 'zone' || (object.kind === 'safety-area' && object.min && object.max)) {
    const x = Number(draft.x)
    const y = Number(draft.y)
    const x2 = Number(draft.x2)
    const y2 = Number(draft.y2)
    if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(x2) || !Number.isFinite(y2)) return
    patch.min = { x: Math.min(x, x2), y: Math.min(y, y2) }
    patch.max = { x: Math.max(x, x2), y: Math.max(y, y2) }
  } else {
    const x = Number(draft.x)
    const y = Number(draft.y)
    const yaw = Number(draft.yaw)
    if (!Number.isFinite(x) || !Number.isFinite(y)) return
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
  let nextCraftProfile: PointCraftProfile | null | undefined = undefined
  if (object.kind === 'path' && props.mode === 'vehicle') {
    pointProfileError.value = ''
    const targetPtName = (draft.name || object.name).trim()
    const targetLow = targetPtName.toLowerCase()
    const parsedAliases = parseAliasesInput(draft.aliasesText)
    if (!parsedAliases.ok) {
      pointProfileError.value = parsedAliases.error
      message.value = parsedAliases.error
      return
    }
    const aliases = parsedAliases.aliases
    const prevLow = object.name.trim().toLowerCase()
    for (const a of aliases) {
      const norms = new Set([a.toLowerCase(), stripSpokenSuffix(a).toLowerCase()])
      for (const otherPt of allPathPointNames.value) {
        const oLow = otherPt.toLowerCase()
        if (oLow === targetLow || oLow === prevLow) continue
        if (norms.has(oLow) || norms.has(stripSpokenSuffix(otherPt).toLowerCase())) {
          pointProfileError.value = `别名「${a}」与地图点位 ${otherPt} 冲突`
          message.value = pointProfileError.value
          return
        }
      }
      for (const [otherKey, otherProf] of Object.entries(pointProfiles.value)) {
        const oLow = otherKey.toLowerCase()
        if (oLow === targetLow || oLow === prevLow) continue
        for (const oa of otherProf.aliases || []) {
          if (norms.has(oa.toLowerCase()) || norms.has(stripSpokenSuffix(oa).toLowerCase())) {
            pointProfileError.value = `别名「${a}」与点位 ${otherKey} 的别名冲突`
            message.value = pointProfileError.value
            return
          }
        }
      }
    }
    let pickObj: PointCraftProfile['pick'] = {
      enabled: false,
      mode: 'blind',
      approach_point: null,
      observe_height: null,
      entry_height: null,
      extend_pos: null,
      post_lift_height: null
    }
    if (draft.pickEnabled) {
      const mode = draft.pickMode === 'vision' ? 'vision' : 'blind'
      const ap = draft.pickApproach.trim() || null
      const obs = parseOptionalIntInput(draft.pickObserveHeight, '观察高度')
      const entry = parseOptionalIntInput(draft.pickEntryHeight, '入叉高度')
      const ext = parseOptionalIntInput(draft.pickExtendPos, '取货伸出距离')
      const lift = parseOptionalIntInput(draft.pickPostLiftHeight, '取后抬升高度')
      if (!obs.ok || !entry.ok || !ext.ok || !lift.ok) {
        const errText = (!obs.ok && obs.error) || (!entry.ok && entry.error) || (!ext.ok && ext.error) || (!lift.ok && lift.error) || '取货参数无效'
        pointProfileError.value = errText
        message.value = errText
        return
      }
      if (!ap) {
        pointProfileError.value = '启用取货工艺时必须选择前置点'
        message.value = pointProfileError.value
        return
      }
      if (ap.toLowerCase() === targetPtName.toLowerCase()) {
        pointProfileError.value = '取货前置点不能与当前点位相同'
        message.value = pointProfileError.value
        return
      }
      if (mode === 'vision' && obs.value === null) {
        pointProfileError.value = '栈板识别取货必须填写观察高度'
        message.value = pointProfileError.value
        return
      }
      if (entry.value === null) {
        pointProfileError.value = '启用取货工艺时必须填写入叉高度'
        message.value = pointProfileError.value
        return
      }
      if (lift.value === null) {
        pointProfileError.value = '启用取货工艺时必须填写取后抬升高度'
        message.value = pointProfileError.value
        return
      }
      if (lift.value < entry.value) {
        pointProfileError.value = '取后抬升高度不能低于入叉高度'
        message.value = pointProfileError.value
        return
      }
      pickObj = {
        enabled: true,
        mode,
        approach_point: ap,
        observe_height: mode === 'vision' ? obs.value : null,
        entry_height: entry.value,
        extend_pos: mode === 'blind' ? ext.value : null,
        post_lift_height: lift.value
      }
    }

    let placeObj: PointCraftProfile['place'] = {
      enabled: false,
      approach_point: null,
      pre_drop_height: null,
      extend_pos: null,
      drop_height: null
    }
    if (draft.placeEnabled) {
      const ap = draft.placeApproach.trim() || null
      const preDrop = parseOptionalIntInput(draft.placePreDropHeight, '放货前对位高度')
      const ext = parseOptionalIntInput(draft.placeExtendPos, '放货伸出距离')
      const drop = parseOptionalIntInput(draft.placeDropHeight, '放货高度')
      if (!preDrop.ok || !ext.ok || !drop.ok) {
        const errText = (!preDrop.ok && preDrop.error) || (!ext.ok && ext.error) || (!drop.ok && drop.error) || '放货参数无效'
        pointProfileError.value = errText
        message.value = errText
        return
      }
      if (!ap) {
        pointProfileError.value = '启用放货工艺时必须选择前置点'
        message.value = pointProfileError.value
        return
      }
      if (ap.toLowerCase() === targetPtName.toLowerCase()) {
        pointProfileError.value = '放货前置点不能与当前点位相同'
        message.value = pointProfileError.value
        return
      }
      if (preDrop.value === null) {
        pointProfileError.value = '启用放货工艺时必须填写放货前对位高度'
        message.value = pointProfileError.value
        return
      }
      if (drop.value === null) {
        pointProfileError.value = '启用放货工艺时必须填写放货高度'
        message.value = pointProfileError.value
        return
      }
      if (preDrop.value < drop.value) {
        pointProfileError.value = '放货前对位高度不能低于放货高度'
        message.value = pointProfileError.value
        return
      }
      placeObj = {
        enabled: true,
        approach_point: ap,
        pre_drop_height: preDrop.value,
        extend_pos: ext.value,
        drop_height: drop.value
      }
    }
    nextCraftProfile =
      aliases.length > 0 || pickObj.enabled || placeObj.enabled
        ? { aliases, pick: pickObj, place: placeObj }
        : null
  }

  const prevName = object.name
  const updateRes = session.value.updateObject(object.uid, patch)
  if (!updateRes.ok) {
    if (updateRes.message) message.value = updateRes.message
    return
  }
  if (object.kind === 'path' && props.mode === 'vehicle' && nextCraftProfile !== undefined) {
    const newName = (patch.name ?? object.name).trim()
    const nextMap = { ...pointProfiles.value }
    const oldKey = findPointProfileKey(prevName)
    if (oldKey && oldKey !== newName) {
      delete nextMap[oldKey]
    }
    // 改名时同步更新其他点位引用到的前置点名
    if (prevName && newName && prevName !== newName) {
      for (const [k, prof] of Object.entries(nextMap)) {
        let changed = false
        const copy: PointCraftProfile = {
          pick: { ...prof.pick },
          place: { ...prof.place }
        }
        if (copy.pick.approach_point && copy.pick.approach_point.toLowerCase() === prevName.toLowerCase()) {
          copy.pick.approach_point = newName
          changed = true
        }
        if (copy.place.approach_point && copy.place.approach_point.toLowerCase() === prevName.toLowerCase()) {
          copy.place.approach_point = newName
          changed = true
        }
        if (changed) nextMap[k] = copy
      }
    }
    const existingKey = findPointProfileKey(newName)
    if (existingKey && existingKey !== newName) delete nextMap[existingKey]
    if (nextCraftProfile === null) {
      delete nextMap[newName]
    } else {
      nextMap[newName] = nextCraftProfile
    }
    pointProfiles.value = nextMap
    pointProfilesDirty.value = true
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
  if (selected.value?.kind === 'path' && props.mode === 'vehicle') {
    const key = findPointProfileKey(selected.value.name)
    if (key) {
      const nextMap = { ...pointProfiles.value }
      delete nextMap[key]
      pointProfiles.value = nextMap
      pointProfilesDirty.value = true
    }
  }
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
    const cleanedProfiles = buildCleanedPointProfiles()
    const saved = await saveVehicleMapAs(saveAsName.value.trim(), payload.map, {
      overwrite: false,
      activate: saveAsActivate.value,
      sourceMap: currentVehicleMapName.value || props.vehicleMapName || '',
      pointProfiles: cleanedProfiles
    })
    saveAsModalOpen.value = false
    session.value.markSaved()
    pointProfiles.value = cleanedProfiles
    pointProfilesDirty.value = false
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
    saveState.value = session.value.dirty || pointProfilesDirty.value ? 'unsaved' : 'saved'
    const msg = err?.response?.data?.message || err?.response?.data?.error || err?.message || '另存为失败'
    saveAsError.value = msg
    message.value = msg
  }
}

// 由父级 HmiMaps 统一轮询 localization-state 并写入 robot.localizationState，此处只按 switchId 被动观察收敛，避免双轮询竞争
watch(
  () => robot.localizationState,
  (st) => {
    const trackedId = editorTrackingSwitchId.value
    if (!trackedId || !st || !st.available) return
    const stillLoading = Boolean(st.mapLoading || st.switchState === 'loading')
    if (stillLoading) return
    if (st.switchId && st.switchId !== trackedId) {
      editorTrackingSwitchId.value = ''
      message.value = st.switchMessage || '3D 地图切换状态已更新，请返回地图列表核对'
      return
    }
    if (st.switchId !== trackedId) return
    editorTrackingSwitchId.value = ''
    if (st.switchState === 'succeeded') {
      reloadNeeds3d.value = false
      message.value =
        st.phaseName === 'TRACKING'
          ? '3D 地图已重新载入并进入定位跟踪'
          : '3D 地图已重新载入，请前往重定位确认初始位姿'
    } else if (st.switchState === 'index_save_failed') {
      reloadNeeds3d.value = false
      message.value = '3D 地图已重新载入，但启动选择未保存，请返回地图列表重试保存'
    } else {
      message.value = st.switchMessage || st.lastMapError || '3D 地图重载失败，请返回地图列表排查'
    }
  },
  { deep: true }
)

async function save(reloadImmediately = false) {
  if (!session.value) return
  saveState.value = 'saving'
  message.value = ''
  try {
    const payload = session.value.toMap()
    if (props.mode === 'vehicle') {
      const targetName = currentVehicleMapName.value || props.vehicleMapName || props.name
      const cleanedProfiles = buildCleanedPointProfiles()
      // 仅修改了点位工艺旁路配置、未改地图本体时，只写旁路文件，不覆写车端地图也不触发重载弹窗
      if (!session.value.dirty && pointProfilesDirty.value && !reloadImmediately) {
        await saveVehicleMapPointProfiles(targetName, cleanedProfiles)
        pointProfiles.value = cleanedProfiles
        pointProfilesDirty.value = false
        saveState.value = 'saved'
        message.value = '点位取/放货工艺配置已保存'
        void robot.refreshPointProfiles()
        return
      }
      const res = await saveVehicleMap(targetName, payload.map, {
        reload: reloadImmediately,
        ...(props.vehicleMapDimension === '3d'
          ? { map2dFromLocalization: payload.map2dFromLocalization }
          : {}),
        ...(pointProfilesDirty.value ? { pointProfiles: cleanedProfiles } : {})
      })
      session.value.markSaved()
      const hadProfileChanges = pointProfilesDirty.value
      if (pointProfilesDirty.value) {
        pointProfiles.value = cleanedProfiles
        pointProfilesDirty.value = false
      }
      if (hadProfileChanges) {
        void robot.refreshPointProfiles()
      }
      saveState.value = 'saved'
      currentIsActive.value = !!(res.isActive || res.isConfigured || res.isLoaded)
      const needs3d = Boolean(
        props.vehicleMapDimension === '3d' && (res.transformChanged || res.needsLoc3dReload)
      )
      reloadNeeds3d.value = needs3d
      if (reloadImmediately) {
        const isAsyncLoading = Boolean(res.activation?.status === 'loading' || res.activation?.accepted)
        message.value = res.reloaded
          ? '已保存并重载车端缓存'
          : isAsyncLoading
            ? res.activation?.message || '已保存并提交 3D 地图重载请求，等待定位节点生效'
            : res.reloadMessage || '地图已保存，但车端未重载'
        if (res.reloaded) {
          reloadNeeds3d.value = false
          editorTrackingSwitchId.value = ''
          void robot.refreshMap(res.name)
        } else if (isAsyncLoading) {
          editorTrackingSwitchId.value = res.activation?.switchId || ''
        }
        emit('saved', {
          projectId: props.projectId,
          name: res.name,
          reloaded: !!res.reloaded,
          loading3d: isAsyncLoading,
          switchId: res.activation?.switchId || '',
          targetName: res.activation?.targetName || res.name,
          message: res.activation?.message
        })
      } else if (res.isActive || currentIsActive.value) {
        message.value = needs3d
          ? '当前 3D 地图坐标变换已保存，请重载 3D 定位地图使变更生效'
          : '当前使用地图已保存（已自动备份）'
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
    const res = await activateVehicleMap(targetName, { reload3d: reloadNeeds3d.value })
    reloadPromptOpen.value = false
    const isAsyncLoading = Boolean(res.status === 'loading' || res.accepted)
    message.value =
      res.message ||
      (isAsyncLoading ? '已提交 3D 地图重载请求，等待定位节点生效' : '已刷新车端地图缓存')
    if (res.reloaded) {
      reloadNeeds3d.value = false
      editorTrackingSwitchId.value = ''
      await robot.refreshMap(res.name || targetName)
    } else if (isAsyncLoading) {
      editorTrackingSwitchId.value = res.switchId || ''
    }
    emit('saved', {
      projectId: props.projectId,
      name: targetName,
      reloaded: !!res.reloaded,
      loading3d: isAsyncLoading,
      switchId: res.switchId || '',
      targetName: res.targetName || targetName,
      message: res.message
    })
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

  // 3. 车端安全/业务区与定位功能区（当前选中区域置顶绘制，避免被上层重叠区域遮挡缩放手柄）
  let deferredSelectedArea: Sem | null = null
  for (const obj of current.objects) {
    if (!visible(obj)) continue
    if (obj.kind === 'safety-area' || obj.kind === 'zone') {
      if (obj.uid === selectedId.value) {
        deferredSelectedArea = obj
        continue
      }
      if (obj.kind === 'safety-area')
        drawSafetyArea(ctx, obj, width, height, false, light, activeRigid)
      else drawZone(ctx, obj, width, height, false, light, activeRigid)
    }
  }
  if (deferredSelectedArea) {
    if (deferredSelectedArea.kind === 'safety-area')
      drawSafetyArea(ctx, deferredSelectedArea, width, height, true, light, activeRigid)
    else drawZone(ctx, deferredSelectedArea, width, height, true, light, activeRigid)
  }

  // 4. PathPoint 路网连线（支持直线与贝塞尔曲线 + 方向箭头 + 选中弯道控制柄）
  drawPathEdges(ctx, current.objects, width, height, light, activeRigid)

  // 5. 点位与特征线对象（工艺库位点与充电桩后置绘制，确保库位点不被普通路径点遮挡）
  const visiblePathPts = current.objects.filter(
    (obj) => obj.kind === 'path' && obj.position && visible(obj)
  )
  const deferredSlots: Sem[] = []
  const deferredCharges: Sem[] = []
  for (const obj of current.objects) {
    if (!visible(obj)) continue
    if (obj.kind === 'safety-area' || obj.kind === 'zone' || obj.kind === 'raw') continue
    if (obj.kind === 'dock' || obj.kind === 'charge') {
      deferredCharges.push(obj)
      continue
    }
    if (obj.kind === 'path' && getPathPointCraft(obj).isSlot) {
      deferredSlots.push(obj)
      continue
    }
    drawSemanticObject(
      ctx,
      obj,
      width,
      height,
      obj.uid === selectedId.value,
      obj.uid === linkFromUid.value || obj.uid === placeChainFromUid.value,
      light,
      false,
      activeRigid,
      activeYawOffset
    )
  }

  // 选中库位点时，高亮其配置的取/放货前置点连线与光环，便于核对入库前置关系
  if (!activeRigid && selected.value && selected.value.kind === 'path' && selected.value.position) {
    const selCraft = getPathPointCraft(selected.value)
    if (selCraft.isSlot) {
      const approachNames = new Set<string>()
      if (selCraft.pickApproach) approachNames.add(selCraft.pickApproach.toLowerCase())
      if (selCraft.placeApproach) approachNames.add(selCraft.placeApproach.toLowerCase())
      if (approachNames.size) {
        const [tx, ty] = screenFromWorld(selected.value.position.x, selected.value.position.y, width, height)
        for (const p of visiblePathPts) {
          if (!p.name || !p.position || !approachNames.has(p.name.toLowerCase())) continue
          const [ax, ay] = screenFromWorld(p.position.x, p.position.y, width, height)
          ctx.save()
          ctx.strokeStyle = light ? 'rgba(234, 88, 12, 0.72)' : 'rgba(251, 146, 60, 0.78)'
          ctx.lineWidth = 2
          ctx.setLineDash([5, 4])
          ctx.beginPath()
          ctx.moveTo(ax, ay)
          ctx.lineTo(tx, ty)
          ctx.stroke()
          ctx.beginPath()
          ctx.arc(ax, ay, 13, 0, Math.PI * 2)
          ctx.stroke()
          ctx.setLineDash([])
          ctx.font = '700 10px sans-serif'
          const tag = '前置'
          const tw = ctx.measureText(tag).width
          ctx.fillStyle = light ? '#ea580c' : '#c2410c'
          ctx.beginPath()
          ctx.roundRect(ax - tw / 2 - 4, ay + 14, tw + 8, 15, 4)
          ctx.fill()
          ctx.fillStyle = '#ffffff'
          ctx.fillText(tag, ax - tw / 2, ay + 25)
          ctx.restore()
        }
      }
    }
  }

  for (const obj of deferredSlots) {
    drawSemanticObject(
      ctx,
      obj,
      width,
      height,
      obj.uid === selectedId.value,
      obj.uid === linkFromUid.value || obj.uid === placeChainFromUid.value,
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
      obj.uid === linkFromUid.value || obj.uid === placeChainFromUid.value,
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

  // 9. 画点 / 连线 / 弯道手柄 / 画区域 实时直操交互叠加层
  if (sidePanel.value !== 'transform') {
    drawAuthoringOverlay(ctx, width, height, light)
  }

  // 10. 实时笔刷 / 橡皮 / 画墙 / 框删预览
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

function drawRectResizeHandles(
  ctx: CanvasRenderingContext2D,
  minPt: Pt,
  maxPt: Pt,
  width: number,
  height: number
) {
  const midX = (minPt.x + maxPt.x) / 2
  const midY = (minPt.y + maxPt.y) / 2
  const corners: Pt[] = [
    { x: minPt.x, y: maxPt.y },
    { x: maxPt.x, y: maxPt.y },
    { x: maxPt.x, y: minPt.y },
    { x: minPt.x, y: minPt.y }
  ]
  const edges: Pt[] = [
    { x: midX, y: maxPt.y },
    { x: midX, y: minPt.y },
    { x: minPt.x, y: midY },
    { x: maxPt.x, y: midY }
  ]
  const half = touchUi.value ? 6 : 5
  ctx.save()
  ctx.setLineDash([])
  // 四角实心橙柄
  for (const pt of corners) {
    const [cx, cy] = screenFromWorld(pt.x, pt.y, width, height)
    ctx.fillStyle = '#f59e0b'
    ctx.strokeStyle = '#ffffff'
    ctx.lineWidth = 1.6
    ctx.fillRect(cx - half, cy - half, half * 2, half * 2)
    ctx.strokeRect(cx - half, cy - half, half * 2, half * 2)
  }
  // 四边中点圆柄
  for (const pt of edges) {
    const [cx, cy] = screenFromWorld(pt.x, pt.y, width, height)
    ctx.fillStyle = '#ffffff'
    ctx.strokeStyle = '#f59e0b'
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.arc(cx, cy, touchUi.value ? 5.5 : 4.5, 0, Math.PI * 2)
    ctx.fill()
    ctx.stroke()
  }
  ctx.restore()
}

function drawSafetyArea(
  ctx: CanvasRenderingContext2D,
  obj: Sem,
  width: number,
  height: number,
  isSelected: boolean,
  light: boolean,
  rigid: Rigid | null = null
) {
  const stroke = isSelected ? '#f59e0b' : areaGroupColor(obj.group)
  const fill = areaGroupFill(obj.group, isSelected)
  const titleText =
    obj.group === 'VelLimitArea' && obj.vel !== undefined
      ? `${obj.name || groupLabel(obj.group)} ${(obj.vel / 1000).toFixed(1)}m/s`
      : obj.name || groupLabel(obj.group)

  ctx.save()
  ctx.strokeStyle = stroke
  ctx.fillStyle = fill
  ctx.lineWidth = isSelected ? 2.6 : 1.7
  ctx.setLineDash(isSelected ? [] : [6, 4])

  if (obj.start && obj.end) {
    const [x1, y1] = mapScreenPoint(obj.start.x, obj.start.y, width, height, rigid)
    const [x2, y2] = mapScreenPoint(obj.end.x, obj.end.y, width, height, rigid)
    ctx.lineWidth = isSelected ? 3.6 : 2.6
    ctx.beginPath()
    ctx.moveTo(x1, y1)
    ctx.lineTo(x2, y2)
    ctx.stroke()
    if (isSelected && !rigid && !obj.readonly) {
      ctx.setLineDash([])
      ctx.fillStyle = '#f59e0b'
      ctx.strokeStyle = '#ffffff'
      ctx.lineWidth = 2
      for (const [ex, ey] of [[x1, y1], [x2, y2]]) {
        ctx.beginPath()
        ctx.arc(ex, ey, touchUi.value ? 8 : 6, 0, Math.PI * 2)
        ctx.fill()
        ctx.stroke()
      }
    }
  } else if (obj.polygon && obj.polygon.length >= 3) {
    let minSx = Infinity
    let maxSx = -Infinity
    let minSy = Infinity
    let maxSy = -Infinity
    const screenPts: [number, number][] = []
    ctx.beginPath()
    obj.polygon.forEach((pt, idx) => {
      const [px, py] = mapScreenPoint(pt.x, pt.y, width, height, rigid)
      screenPts.push([px, py])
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
    if (maxSx - minSx > 44 && maxSy - minSy > 20) {
      ctx.setLineDash([])
      ctx.font = '600 11px sans-serif'
      ctx.fillStyle = light ? '#9a3412' : '#fdba74'
      ctx.fillText(titleText, minSx + 6, minSy + 14)
    }
    if (isSelected && !rigid && !obj.readonly) {
      ctx.setLineDash([])
      // 边中点加点按钮（+）
      for (let i = 0; i < screenPts.length; i += 1) {
        const [ax, ay] = screenPts[i]
        const [bx, by] = screenPts[(i + 1) % screenPts.length]
        if (Math.hypot(bx - ax, by - ay) < 28) continue
        const mx = (ax + bx) / 2
        const my = (ay + by) / 2
        ctx.fillStyle = light ? '#ffffff' : '#0f172a'
        ctx.strokeStyle = '#38bdf8'
        ctx.lineWidth = 1.6
        ctx.beginPath()
        ctx.arc(mx, my, 6, 0, Math.PI * 2)
        ctx.fill()
        ctx.stroke()
        ctx.fillStyle = '#38bdf8'
        ctx.font = '700 10px sans-serif'
        ctx.textAlign = 'center'
        ctx.textBaseline = 'middle'
        ctx.fillText('+', mx, my + 0.5)
      }
      // 顶点圆柄
      for (const [vx, vy] of screenPts) {
        ctx.fillStyle = '#f59e0b'
        ctx.strokeStyle = '#ffffff'
        ctx.lineWidth = 2
        ctx.beginPath()
        ctx.arc(vx, vy, touchUi.value ? 8 : 6, 0, Math.PI * 2)
        ctx.fill()
        ctx.stroke()
      }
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
    if (maxSx - minSx > 44 && maxSy - minSy > 20) {
      ctx.setLineDash([])
      ctx.font = '600 11px sans-serif'
      ctx.fillStyle = light ? '#9a3412' : '#fdba74'
      ctx.fillText(titleText, minSx + 6, minSy + 14)
    }
    if (isSelected && !rigid && !obj.readonly) {
      drawRectResizeHandles(ctx, obj.min, obj.max, width, height)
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
    ctx.fillText(titleText, px + 10, py + 4)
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
    drawRectResizeHandles(ctx, obj.min, obj.max, width, height)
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

  const sel = selectedEdge.value
  const hov = hoverEdge.value

  ctx.save()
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
      const isEdgeSelected =
        !rigid &&
        !!sel &&
        ((sel.fromUid === obj.uid && sel.toUid === target.uid) ||
          (sel.fromUid === target.uid && sel.toUid === obj.uid))
      const isEdgeHovered =
        !rigid &&
        !isEdgeSelected &&
        !!hov &&
        ((hov.fromUid === obj.uid && hov.toUid === target.uid) ||
          (hov.fromUid === target.uid && hov.toUid === obj.uid))

      ctx.lineWidth = isEdgeSelected ? 3.8 : isEdgeHovered ? 3.2 : 2
      ctx.strokeStyle = isEdgeSelected
        ? '#f59e0b'
        : isEdgeHovered
          ? '#38bdf8'
          : isBack
            ? light
              ? 'rgba(217, 119, 6, 0.78)'
              : 'rgba(251, 191, 36, 0.75)'
            : light
              ? 'rgba(2, 132, 199, 0.72)'
              : 'rgba(56, 189, 248, 0.72)'

      const isBezier = isBezierConn(conn)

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
        ctx.moveTo(mx + Math.cos(ang) * 7, my + Math.sin(ang) * 7)
        ctx.lineTo(mx + Math.cos(ang + 2.5) * 5.5, my + Math.sin(ang + 2.5) * 5.5)
        ctx.lineTo(mx + Math.cos(ang - 2.5) * 5.5, my + Math.sin(ang - 2.5) * 5.5)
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

  // 已配置取/放货工艺的路径点：渲染高辨识度「库位点」地标框 + 托盘图标 + 始终可见的双段工艺标签
  const craft = getPathPointCraft(obj)
  if (obj.kind === 'path' && craft.isSlot) {
    drawCanvasSlotMarker(ctx, sx, sy, (obj.yaw || 0) + yawOffsetDeg, craft, {
      light,
      isSelected,
      isLinkOrigin
    })
    if (obj.name) {
      drawCanvasSlotLabel(ctx, sx, sy, obj.name, craft, {
        light,
        isSelected,
        labelBelow,
        alias: view.scale >= 0.025 || isSelected ? craft.firstAlias : ''
      })
    }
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
    const aliasSuffix = obj.kind === 'path' && craft.firstAlias ? ` · ${craft.firstAlias}` : ''
    const labelText = isChargeLike ? `⚡ ${obj.name}` : `${obj.name}${aliasSuffix}`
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

function drawAuthoringOverlay(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  light: boolean
) {
  const current = session.value
  if (!current) return

  // 1. 选中贝塞尔弯道的交互控制手柄（C1 / C2 + 切线虚线 + 相邻直线相切参考线）
  const bz = getSelectedEdgeBezierWorld()
  if (bz && selectedEdgeInfo.value) {
    const tangency = current.getBezierEdgeTangency(
      selectedEdgeInfo.value.fromUid,
      selectedEdgeInfo.value.toUid
    )
    const [ax, ay] = screenFromWorld(bz.a.x, bz.a.y, width, height)
    const [bx, by] = screenFromWorld(bz.b.x, bz.b.y, width, height)
    const [c1x, c1y] = screenFromWorld(bz.c1.x, bz.c1.y, width, height)
    const [c2x, c2y] = screenFromWorld(bz.c2.x, bz.c2.y, width, height)
    ctx.save()

    // 相邻直线延长切线参考线（绿色=已相切，琥珀色=未相切）
    for (const ep of [tangency.start, tangency.end]) {
      if (!ep) continue
      const rayLen = Math.max(
        Math.hypot(ep.handleWorld.x - ep.nodePos.x, ep.handleWorld.y - ep.nodePos.y) + 800,
        1800
      )
      const tip = {
        x: ep.nodePos.x + ep.desiredInDir.x * rayLen,
        y: ep.nodePos.y + ep.desiredInDir.y * rayLen
      }
      const [nx, ny] = screenFromWorld(ep.nodePos.x, ep.nodePos.y, width, height)
      const [tx, ty] = screenFromWorld(tip.x, tip.y, width, height)
      ctx.strokeStyle = ep.isTangent
        ? 'rgba(34, 197, 94, 0.85)'
        : 'rgba(245, 158, 11, 0.72)'
      ctx.lineWidth = ep.isTangent ? 2 : 1.5
      ctx.setLineDash([6, 4])
      ctx.beginPath()
      ctx.moveTo(nx, ny)
      ctx.lineTo(tx, ty)
      ctx.stroke()
      ctx.setLineDash([])

      // 端点相切状态标牌
      const pillText = ep.isTangent
        ? `✓ ${ep.nodeName} 相切`
        : `${ep.nodeName} 偏角 ${ep.angleDiffDeg.toFixed(1)}°`
      drawFloatingPill(
        ctx,
        nx,
        ny - 28,
        pillText,
        ep.isTangent ? 'rgba(22, 163, 74, 0.92)' : 'rgba(245, 158, 11, 0.92)',
        ep.isTangent ? '#ffffff' : '#0f172a'
      )
    }

    ctx.strokeStyle = light ? 'rgba(217, 119, 6, 0.7)' : 'rgba(251, 191, 36, 0.75)'
    ctx.lineWidth = 1.6
    ctx.setLineDash([5, 4])
    ctx.beginPath()
    ctx.moveTo(ax, ay)
    ctx.lineTo(c1x, c1y)
    ctx.moveTo(bx, by)
    ctx.lineTo(c2x, c2y)
    ctx.stroke()
    ctx.setLineDash([])

    const r = touchUi.value ? 12 : 9
    for (const [labelTxt, hx, hy, active] of [
      ['1', c1x, c1y, drag?.kind === 'bezier-c1' || hoverHandleKind.value === 'bezier-c1'],
      ['2', c2x, c2y, drag?.kind === 'bezier-c2' || hoverHandleKind.value === 'bezier-c2']
    ] as [string, number, number, boolean][]) {
      ctx.fillStyle = active ? '#f59e0b' : light ? '#ffffff' : '#0f172a'
      ctx.strokeStyle = '#f59e0b'
      ctx.lineWidth = 2.4
      ctx.beginPath()
      ctx.arc(hx, hy, r, 0, Math.PI * 2)
      ctx.fill()
      ctx.stroke()
      ctx.fillStyle = active ? '#0f172a' : '#f59e0b'
      ctx.font = '700 11px sans-serif'
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(labelTxt, hx, hy + 0.5)
    }
    ctx.restore()
  }

  // 1.5 选中或拖动路径点时，显示贝塞尔出弯切线 / 两段直线共线参考线与实时偏角提示
  if (
    selected.value?.kind === 'path' &&
    !selectedEdgeInfo.value &&
    sidePanel.value !== 'transform'
  ) {
    const checks = current.getPointTangencyChecks(selected.value.uid)
    if (checks.length) {
      ctx.save()
      for (const chk of checks) {
        const [hx, hy] = screenFromWorld(chk.handleWorld.x, chk.handleWorld.y, width, height)
        const [jx, jy] = screenFromWorld(chk.junctionPos.x, chk.junctionPos.y, width, height)
        const [sx, sy] = screenFromWorld(chk.straightPos.x, chk.straightPos.y, width, height)

        if (chk.kind === 'straight-mid') {
          // 中间点：绘制两端点直连共线参考虚线（如 p4 -- p6）
          ctx.strokeStyle = chk.isTangent
            ? 'rgba(34, 197, 94, 0.92)'
            : 'rgba(245, 158, 11, 0.85)'
          ctx.lineWidth = chk.isTangent ? 2.2 : 1.8
          ctx.setLineDash([7, 5])
          ctx.beginPath()
          ctx.moveTo(hx, hy)
          ctx.lineTo(sx, sy)
          ctx.stroke()
          ctx.setLineDash([])

          ctx.strokeStyle = chk.isTangent ? '#22c55e' : '#f59e0b'
          ctx.lineWidth = 2
          ctx.beginPath()
          ctx.arc(jx, jy, 12, 0, Math.PI * 2)
          ctx.stroke()

          const pillText = chk.isTangent
            ? `✓ ${chk.bezierOtherName}-${chk.junctionName}-${chk.straightName} 共线`
            : `${chk.bezierOtherName}-${chk.junctionName}-${chk.straightName} 折角 ${chk.angleDiffDeg.toFixed(1)}°`
          drawFloatingPill(
            ctx,
            jx,
            jy - 30,
            pillText,
            chk.isTangent ? 'rgba(22, 163, 74, 0.92)' : 'rgba(245, 158, 11, 0.92)',
            chk.isTangent ? '#ffffff' : '#0f172a'
          )
          continue
        }

        const segLen = Math.hypot(
          chk.straightPos.x - chk.junctionPos.x,
          chk.straightPos.y - chk.junctionPos.y
        )
        const rayLen = Math.max(segLen + 1200, 2400)
        const tip = {
          x: chk.junctionPos.x + chk.exitDir.x * rayLen,
          y: chk.junctionPos.y + chk.exitDir.y * rayLen
        }
        const [tx, ty] = screenFromWorld(tip.x, tip.y, width, height)

        // 前一段参考线（贝塞尔控制柄或前一段直线到交汇点）
        ctx.strokeStyle = light ? 'rgba(100, 116, 139, 0.45)' : 'rgba(148, 163, 184, 0.45)'
        ctx.lineWidth = 1.2
        ctx.setLineDash([4, 4])
        ctx.beginPath()
        ctx.moveTo(hx, hy)
        ctx.lineTo(jx, jy)
        ctx.stroke()

        // 交汇点向直线方向的出弯切线 / 共线延长射线
        ctx.strokeStyle = chk.isTangent
          ? 'rgba(34, 197, 94, 0.92)'
          : 'rgba(245, 158, 11, 0.85)'
        ctx.lineWidth = chk.isTangent ? 2.2 : 1.8
        ctx.setLineDash([7, 5])
        ctx.beginPath()
        ctx.moveTo(jx, jy)
        ctx.lineTo(tx, ty)
        ctx.stroke()
        ctx.setLineDash([])

        // 交汇点外环提示
        ctx.strokeStyle = chk.isTangent ? '#22c55e' : '#f59e0b'
        ctx.lineWidth = 2
        ctx.beginPath()
        ctx.arc(jx, jy, 12, 0, Math.PI * 2)
        ctx.stroke()

        // 实时相切 / 共线状态标牌（沿直线偏移，避免遮挡点名）
        const midX = jx + (sx - jx) * 0.48
        const midY = jy + (sy - jy) * 0.48
        const ddx = sx - jx
        const ddy = sy - jy
        const dLen = Math.hypot(ddx, ddy) || 1
        const offX = (-ddy / dLen) * 26
        const offY = (ddx / dLen) * 26
        const pillText =
          chk.kind === 'bezier'
            ? chk.isTangent
              ? `✓ 与 ${chk.bezierOtherName}-${chk.junctionName} 相切`
              : `与 ${chk.bezierOtherName}-${chk.junctionName} 出弯偏角 ${chk.angleDiffDeg.toFixed(1)}°`
            : chk.isTangent
              ? `✓ 与 ${chk.bezierOtherName}-${chk.junctionName} 共线`
              : `与 ${chk.bezierOtherName}-${chk.junctionName} 偏角 ${chk.angleDiffDeg.toFixed(1)}°`
        drawFloatingPill(
          ctx,
          midX + offX,
          midY + offY,
          pillText,
          chk.isTangent ? 'rgba(22, 163, 74, 0.92)' : 'rgba(245, 158, 11, 0.92)',
          chk.isTangent ? '#ffffff' : '#0f172a'
        )
      }
      ctx.restore()
    }
  }

  // 2. 正在缩放区域或线段时的实时尺寸标牌
  if (drag?.kind === 'handle' && selected.value) {
    const o = selected.value
    if (o.start && o.end) {
      const [x1, y1] = screenFromWorld(o.start.x, o.start.y, width, height)
      const [x2, y2] = screenFromWorld(o.end.x, o.end.y, width, height)
      const lenM = (Math.hypot(o.end.x - o.start.x, o.end.y - o.start.y) / 1000).toFixed(2)
      drawFloatingPill(ctx, (x1 + x2) / 2, (y1 + y2) / 2 - 20, `长 ${lenM} m`, '#f59e0b', '#0f172a')
    } else if (o.min && o.max) {
      const [cx, cy] = screenFromWorld((o.min.x + o.max.x) / 2, o.max.y, width, height)
      const wM = ((o.max.x - o.min.x) / 1000).toFixed(2)
      const hM = ((o.max.y - o.min.y) / 1000).toFixed(2)
      drawFloatingPill(ctx, cx, cy - 20, `${wM} m × ${hM} m`, '#f59e0b', '#0f172a')
    }
  }

  // 3. 画点模式：对齐吸附参考线 + 落点虚影 + 自动连线预览 + 拖拽定朝向箭头
  if (tool.value === 'place' && pending.value && !isLineGroup(pending.value)) {
    const activePt =
      drag?.kind === 'place-point'
        ? drag.start
        : cursorWorld
          ? snapPlaceWorld(cursorWorld).pt
          : null

    if (activePt) {
      const [px, py] = screenFromWorld(activePt.x, activePt.y, width, height)
      ctx.save()

      // X/Y 对齐辅助虚线
      if (snapGuides.value.x !== undefined) {
        const [gx] = screenFromWorld(snapGuides.value.x, activePt.y, width, height)
        ctx.strokeStyle = 'rgba(56, 189, 248, 0.72)'
        ctx.lineWidth = 1.2
        ctx.setLineDash([4, 4])
        ctx.beginPath()
        ctx.moveTo(gx, 0)
        ctx.lineTo(gx, height)
        ctx.stroke()
      }
      if (snapGuides.value.y !== undefined) {
        const [, gy] = screenFromWorld(activePt.x, snapGuides.value.y, width, height)
        ctx.strokeStyle = 'rgba(56, 189, 248, 0.72)'
        ctx.lineWidth = 1.2
        ctx.setLineDash([4, 4])
        ctx.beginPath()
        ctx.moveTo(0, gy)
        ctx.lineTo(width, gy)
        ctx.stroke()
      }
      ctx.setLineDash([])

      // PathPoint 自动连线预览
      if (pending.value === 'PathPoint' && placeAutoLink.value && placeChainFromUid.value) {
        const prev = current.objects.find((o) => o.uid === placeChainFromUid.value)?.position
        if (prev) {
          // 若上一点连有贝塞尔曲线或前一段直线且正在续画直线，绘制出弯切线 / 共线延长参考射线
          if (!linkCurveMode.value) {
            const tRays = current.getTangentSnapRaysForNewPoint(placeChainFromUid.value)
            const vxCur = activePt.x - prev.x
            const vyCur = activePt.y - prev.y
            const curLen = Math.hypot(vxCur, vyCur)
            for (const ray of tRays) {
              const isSnapped =
                !!snapGuides.value.tangentRay &&
                snapGuides.value.tangentRay.otherUid === ray.otherUid &&
                snapGuides.value.tangentRay.kind === ray.kind
              // 直线延长参考线仅在吸附或光标处于前向 30° 扇区内显示，避免直角拐弯时视觉干扰
              if (ray.kind === 'straight-ext' && !isSnapped) {
                if (curLen < 50) continue
                const cosAng = (vxCur * ray.dir.x + vyCur * ray.dir.y) / curLen
                if (cosAng < Math.cos((30 * Math.PI) / 180)) continue
              }
              const rayLen = Math.max(curLen + 1200, 2400)
              const [rx0, ry0] = screenFromWorld(ray.anchor.x, ray.anchor.y, width, height)
              const [rx1, ry1] = screenFromWorld(
                ray.anchor.x + ray.dir.x * rayLen,
                ray.anchor.y + ray.dir.y * rayLen,
                width,
                height
              )
              ctx.strokeStyle = isSnapped
                ? 'rgba(34, 197, 94, 0.92)'
                : 'rgba(245, 158, 11, 0.55)'
              ctx.lineWidth = isSnapped ? 2.2 : 1.4
              ctx.setLineDash([7, 5])
              ctx.beginPath()
              ctx.moveTo(rx0, ry0)
              ctx.lineTo(rx1, ry1)
              ctx.stroke()
              ctx.setLineDash([])
            }
          }

          const [ax, ay] = screenFromWorld(prev.x, prev.y, width, height)
          ctx.strokeStyle = snapGuides.value.tangentRay ? '#22c55e' : '#38bdf8'
          ctx.lineWidth = 2.2
          ctx.setLineDash([6, 4])
          ctx.beginPath()
          ctx.moveTo(ax, ay)
          if (linkCurveMode.value) {
            const ctrl = computeDefaultBezierControls(prev, activePt)
            const [c1x, c1y] = screenFromWorld(prev.x + ctrl.x1, prev.y + ctrl.y1, width, height)
            const [c2x, c2y] = screenFromWorld(prev.x + ctrl.x2, prev.y + ctrl.y2, width, height)
            ctx.bezierCurveTo(c1x, c1y, c2x, c2y, px, py)
          } else {
            ctx.lineTo(px, py)
          }
          ctx.stroke()
          ctx.setLineDash([])
          const distM = (Math.hypot(activePt.x - prev.x, activePt.y - prev.y) / 1000).toFixed(2)
          const pillTxt = snapGuides.value.tangentRay
            ? snapGuides.value.tangentRay.kind === 'straight-ext'
              ? `${distM} m · ✓ 共线`
              : `${distM} m · ✓ 相切`
            : `${distM} m`
          drawFloatingPill(
            ctx,
            (ax + px) / 2,
            (ay + py) / 2 - 16,
            pillTxt,
            snapGuides.value.tangentRay ? 'rgba(22, 163, 74, 0.92)' : 'rgba(15, 23, 42, 0.88)',
            snapGuides.value.tangentRay ? '#ffffff' : '#7dd3fc'
          )
        }
      }

      // 落点虚影
      ctx.fillStyle = 'rgba(45, 212, 191, 0.35)'
      ctx.strokeStyle = '#2dd4bf'
      ctx.lineWidth = 2
      ctx.beginPath()
      ctx.arc(px, py, 8, 0, Math.PI * 2)
      ctx.fill()
      ctx.stroke()

      // 按下拖动定朝向箭头与角度浮标
      if (drag?.kind === 'place-point' && drag.placeHasYawDrag) {
        const yawVal = drag.placeYaw || 0
        const rad = (yawVal * Math.PI) / 180
        const len = 48
        const ax = px + Math.cos(rad) * len
        const ay = py - Math.sin(rad) * len
        ctx.strokeStyle = '#f59e0b'
        ctx.lineWidth = 3
        ctx.beginPath()
        ctx.moveTo(px, py)
        ctx.lineTo(ax, ay)
        ctx.stroke()
        ctx.fillStyle = '#f59e0b'
        ctx.beginPath()
        ctx.arc(ax, ay, 6, 0, Math.PI * 2)
        ctx.fill()
        drawFloatingPill(ctx, ax, ay - 22, `朝向 ${yawVal}°`, '#f59e0b', '#0f172a')
      }
      ctx.restore()
    }
  }

  // 4. 连线模式：橡皮筋连线/弯道预览 + 目标路径点高亮吸附环
  if (tool.value === 'link') {
    const hoverObj = hoverPathUid.value
      ? current.objects.find((o) => o.uid === hoverPathUid.value)
      : null
    if (hoverObj?.position) {
      const [hx, hy] = screenFromWorld(hoverObj.position.x, hoverObj.position.y, width, height)
      ctx.save()
      ctx.strokeStyle = '#a3e635'
      ctx.lineWidth = 2.6
      ctx.beginPath()
      ctx.arc(hx, hy, 15, 0, Math.PI * 2)
      ctx.stroke()
      ctx.restore()
    }
    if (linkFromUid.value) {
      const fromObj = current.objects.find((o) => o.uid === linkFromUid.value)
      const targetPt = hoverObj?.position || cursorWorld
      if (fromObj?.position && targetPt) {
        const [ax, ay] = screenFromWorld(fromObj.position.x, fromObj.position.y, width, height)
        const [bx, by] = screenFromWorld(targetPt.x, targetPt.y, width, height)
        const alreadyLinked =
          !!hoverObj && (fromObj.connections || []).some((c) => c.name === hoverObj.name)
        ctx.save()
        ctx.strokeStyle = alreadyLinked ? '#ef4444' : linkCurveMode.value ? '#f59e0b' : '#38bdf8'
        ctx.lineWidth = 2.8
        ctx.setLineDash([7, 5])
        ctx.beginPath()
        ctx.moveTo(ax, ay)
        if (linkCurveMode.value && !alreadyLinked) {
          const ctrl = computeDefaultBezierControls(fromObj.position, targetPt)
          const [c1x, c1y] = screenFromWorld(fromObj.position.x + ctrl.x1, fromObj.position.y + ctrl.y1, width, height)
          const [c2x, c2y] = screenFromWorld(fromObj.position.x + ctrl.x2, fromObj.position.y + ctrl.y2, width, height)
          ctx.bezierCurveTo(c1x, c1y, c2x, c2y, bx, by)
        } else {
          ctx.lineTo(bx, by)
        }
        ctx.stroke()
        ctx.setLineDash([])
        const distM = (Math.hypot(targetPt.x - fromObj.position.x, targetPt.y - fromObj.position.y) / 1000).toFixed(2)
        const tag = hoverObj
          ? alreadyLinked
            ? `点击断开 ${fromObj.name} ✕ ${hoverObj.name}`
            : `${distM} m · 点击${linkCurveMode.value ? '弯道' : ''}连接 ${hoverObj.name}`
          : `${distM} m`
        drawFloatingPill(
          ctx,
          (ax + bx) / 2,
          (ay + by) / 2 - 18,
          tag,
          alreadyLinked ? '#ef4444' : 'rgba(15, 23, 42, 0.92)',
          alreadyLinked ? '#ffffff' : '#f8fafc'
        )
        ctx.restore()
      }
    }
  }

  // 5. 画区域/画线段预览（拖框矩形 / 拖线段 / 多边形逐点预览）
  if (drag?.kind === 'draw-rect' && pending.value) {
    const [x1, y1] = screenFromWorld(drag.start.x, drag.start.y, width, height)
    const [x2, y2] = screenFromWorld(drag.last.x, drag.last.y, width, height)
    const isZone = ZONE_GROUPS.includes(pending.value as any)
    const stroke = isZone ? '#38bdf8' : areaGroupColor(pending.value)
    const fill = isZone ? 'rgba(56, 189, 248, 0.16)' : areaGroupFill(pending.value, true)
    ctx.save()
    ctx.fillStyle = fill
    ctx.strokeStyle = stroke
    ctx.lineWidth = 2.4
    ctx.setLineDash([6, 4])
    ctx.fillRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1))
    ctx.strokeRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1))
    ctx.setLineDash([])
    const wM = (Math.abs(drag.last.x - drag.start.x) / 1000).toFixed(2)
    const hM = (Math.abs(drag.last.y - drag.start.y) / 1000).toFixed(2)
    drawFloatingPill(
      ctx,
      (x1 + x2) / 2,
      Math.min(y1, y2) - 18,
      `${label(pending.value)} ${wM} m × ${hM} m`,
      'rgba(15, 23, 42, 0.92)',
      '#f8fafc'
    )
    ctx.restore()
  }

  if (drag?.kind === 'draw-line' && pending.value) {
    const [x1, y1] = screenFromWorld(drag.start.x, drag.start.y, width, height)
    const [x2, y2] = screenFromWorld(drag.last.x, drag.last.y, width, height)
    ctx.save()
    ctx.strokeStyle = pending.value === 'ForbiddenLine' ? '#ef4444' : '#c084fc'
    ctx.lineWidth = 3
    ctx.setLineDash([6, 4])
    ctx.beginPath()
    ctx.moveTo(x1, y1)
    ctx.lineTo(x2, y2)
    ctx.stroke()
    ctx.setLineDash([])
    const lenM = (Math.hypot(drag.last.x - drag.start.x, drag.last.y - drag.start.y) / 1000).toFixed(2)
    drawFloatingPill(ctx, (x1 + x2) / 2, (y1 + y2) / 2 - 18, `${label(pending.value)} ${lenM} m`, 'rgba(15, 23, 42, 0.92)', '#f8fafc')
    ctx.restore()
  }

  if (tool.value === 'area' && areaDrawShape.value === 'polygon' && areaPolyPoints.value.length && pending.value) {
    const pts = areaPolyPoints.value
    const stroke = areaGroupColor(pending.value)
    const fill = areaGroupFill(pending.value, true)
    const closeTol = (touchUi.value ? 24 : 16) / view.scale
    const nearStart =
      pts.length >= 3 &&
      !!cursorWorld &&
      Math.hypot(cursorWorld.x - pts[0].x, cursorWorld.y - pts[0].y) <= closeTol

    ctx.save()
    ctx.fillStyle = fill
    ctx.strokeStyle = stroke
    ctx.lineWidth = 2.2
    ctx.beginPath()
    pts.forEach((pt, idx) => {
      const [sx, sy] = screenFromWorld(pt.x, pt.y, width, height)
      if (idx === 0) ctx.moveTo(sx, sy)
      else ctx.lineTo(sx, sy)
    })
    if (cursorWorld && !nearStart) {
      const [cx, cy] = screenFromWorld(cursorWorld.x, cursorWorld.y, width, height)
      ctx.lineTo(cx, cy)
    }
    if (pts.length >= 2) ctx.closePath()
    ctx.fill()
    ctx.stroke()

    pts.forEach((pt, idx) => {
      const [sx, sy] = screenFromWorld(pt.x, pt.y, width, height)
      ctx.fillStyle = idx === 0 && nearStart ? '#22c55e' : '#f59e0b'
      ctx.strokeStyle = '#ffffff'
      ctx.lineWidth = 2
      ctx.beginPath()
      ctx.arc(sx, sy, idx === 0 && nearStart ? 10 : 6, 0, Math.PI * 2)
      ctx.fill()
      ctx.stroke()
    })
    if (nearStart) {
      const [s0x, s0y] = screenFromWorld(pts[0].x, pts[0].y, width, height)
      drawFloatingPill(ctx, s0x, s0y - 24, '点击封闭区域', '#22c55e', '#0f172a')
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
  selectedEdge.value = null
  linkFromUid.value = ''
  placeChainFromUid.value = ''
  areaPolyPoints.value = []
  addPanelOpen.value = false
  areaPanelOpen.value = false
  pending.value = ''
  tool.value = 'pointer'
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
  reloadPromptOpen.value = false
  reloadNeeds3d.value = false
  reloadError.value = ''
  editorTrackingSwitchId.value = ''
  bumpTick()
  fit()
  void loadPointProfilesForMap(currentVehicleMapName.value)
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
  editorTrackingSwitchId.value = ''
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

.float-bar.shifted {
  left: calc((100% - 320px) / 2);
  max-width: calc(100% - 344px);
}

.bar-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.bar-close {
  width: 26px;
  height: 26px;
  border-radius: 7px;
  border: 1px solid var(--ed-line);
  background: var(--ed-card);
  color: var(--ed-text);
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
}

.swatch-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 999px;
  margin-right: 5px;
  vertical-align: middle;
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

.slot-stat {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: #fb923c;
  font-weight: 700;
}

.editor.theme-light .slot-stat {
  color: #c2410c;
}

.slot-swatch {
  width: 10px;
  height: 10px;
  border-radius: 3px;
  background: #ea580c;
  box-shadow: 0 0 0 1.5px rgba(251, 146, 60, 0.7);
  display: inline-block;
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

.tangency-list,
.tangency-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.area-params-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.area-fields-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.area-field-full {
  grid-column: 1 / -1;
}

.field-grid-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}

.area-sync-row {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.overlap-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.layer-sublist {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-left: 14px;
}

.layer-item.sub {
  font-size: 12px;
  padding: 3px 6px;
}

.layer-area-picker {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 6px;
  border-top: 1px dashed var(--ed-border);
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
  grid-template-columns: 1fr 78px 46px 36px;
  gap: 5px;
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

.craft-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  border-radius: 10px;
  border: 1px solid var(--ed-line);
  background: var(--ed-card);
}

.craft-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 8px 0 4px 10px;
  border-left: 2px solid var(--ed-accent);
}

.craft-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
</style>
