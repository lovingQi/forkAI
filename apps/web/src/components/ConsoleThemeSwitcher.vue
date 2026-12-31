<template>
  <el-dropdown
    trigger="click"
    placement="bottom-end"
    popper-class="console-theme-popper"
    @command="onSelect"
  >
    <button
      type="button"
      class="theme-trigger"
      :class="{ compact }"
      data-testid="console-theme-switcher"
      :title="`切换界面主题（当前：${themeStore.currentMeta.fullLabel}）`"
      aria-label="切换界面主题"
    >
      <span
        class="swatch-pair"
        :style="{
          background: `linear-gradient(135deg, ${themeStore.currentMeta.bgSwatch} 50%, ${themeStore.currentMeta.swatch} 50%)`
        }"
        aria-hidden="true"
      />
      <span v-if="!compact" class="trigger-prefix">主题:</span>
      <span v-if="!iconOnly" class="trigger-label">{{ themeStore.currentMeta.label }}</span>
      <svg class="trigger-caret" viewBox="0 0 12 12" fill="none" aria-hidden="true">
        <path d="M3 4.5L6 7.5L9 4.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />
      </svg>
    </button>

    <template #dropdown>
      <el-dropdown-menu class="theme-menu">
        <div class="theme-menu-head">后台调试屏主题</div>
        <el-dropdown-item
          v-for="item in themeStore.themes"
          :key="item.id"
          :command="item.id"
          class="theme-item"
          :class="{ active: themeStore.theme === item.id }"
          :data-testid="`console-theme-option-${item.id}`"
        >
          <span
            class="opt-swatch"
            :style="{
              background: `linear-gradient(135deg, ${item.bgSwatch} 52%, ${item.swatch} 52%)`
            }"
            aria-hidden="true"
          />
          <span class="opt-body">
            <span class="opt-title-row">
              <span class="opt-name">{{ item.fullLabel }}</span>
              <span class="opt-mode">{{ item.mode === 'light' ? '亮色' : '暗色' }}</span>
            </span>
            <span class="opt-desc">{{ item.desc }}</span>
          </span>
          <svg
            v-if="themeStore.theme === item.id"
            class="opt-check"
            viewBox="0 0 16 16"
            fill="none"
            aria-hidden="true"
          >
            <path d="M3.5 8.5L6.5 11.5L12.5 4.8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </el-dropdown-item>
      </el-dropdown-menu>
    </template>
  </el-dropdown>
</template>

<script setup lang="ts">
import { useConsoleThemeStore, type ConsoleThemeId } from '@/stores/consoleTheme'

defineProps<{ compact?: boolean; iconOnly?: boolean }>()

const themeStore = useConsoleThemeStore()

function onSelect(id: ConsoleThemeId) {
  themeStore.setTheme(id)
}
</script>

<style scoped>
.theme-trigger {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 9px;
  border-radius: var(--hud-radius-sm, 6px);
  border: 1px solid var(--hud-line);
  background: var(--hud-surface-2, var(--hud-bg-2));
  color: var(--hud-text);
  font-size: 12px;
  font-family: var(--hud-sans);
  cursor: pointer;
  transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease, transform 120ms ease;
  white-space: nowrap;
}
.theme-trigger:hover {
  border-color: var(--hud-line-strong);
  background: var(--hud-surface-hover);
}
.theme-trigger:active {
  transform: scale(0.97);
}
.theme-trigger:focus-visible {
  outline: 2px solid var(--hud-accent);
  outline-offset: 1px;
}
.theme-trigger.compact {
  padding: 0 7px;
  gap: 5px;
}
.swatch-pair {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: 1px solid var(--hud-line-strong);
  flex: none;
}
.trigger-prefix {
  color: var(--hud-muted);
}
.trigger-label {
  font-weight: 600;
  color: var(--hud-text);
}
.trigger-caret {
  width: 12px;
  height: 12px;
  color: var(--hud-muted);
  flex: none;
}
</style>

<style>
.console-theme-popper.el-popper {
  background: var(--hud-surface-2, #151f32) !important;
  border: 1px solid var(--hud-line-strong) !important;
  border-radius: var(--hud-radius, 8px) !important;
  box-shadow: var(--hud-shadow, 0 10px 28px rgba(0, 0, 0, 0.35)) !important;
  padding: 4px !important;
}
.console-theme-popper .el-popper__arrow::before {
  background: var(--hud-surface-2, #151f32) !important;
  border-color: var(--hud-line-strong) !important;
}
.console-theme-popper .theme-menu {
  background: transparent !important;
  border: 0 !important;
  padding: 2px !important;
  min-width: 226px;
}
.console-theme-popper .theme-menu-head {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--hud-muted);
  padding: 6px 10px 4px;
  user-select: none;
}
.console-theme-popper .theme-item.el-dropdown-menu__item {
  display: flex !important;
  align-items: center;
  gap: 10px;
  padding: 8px 10px !important;
  border-radius: var(--hud-radius-sm, 6px);
  color: var(--hud-text) !important;
  line-height: 1.25 !important;
  transition: background-color 140ms ease, color 140ms ease;
}
.console-theme-popper .theme-item.el-dropdown-menu__item:hover,
.console-theme-popper .theme-item.el-dropdown-menu__item:focus {
  background: var(--hud-surface-hover) !important;
  color: var(--hud-text) !important;
}
.console-theme-popper .theme-item.active.el-dropdown-menu__item {
  background: var(--hud-accent-soft) !important;
}
.console-theme-popper .opt-swatch {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  border: 1.5px solid var(--hud-line-strong);
  flex: none;
}
.console-theme-popper .opt-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
  min-width: 0;
}
.console-theme-popper .opt-title-row {
  display: flex;
  align-items: center;
  gap: 6px;
}
.console-theme-popper .opt-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--hud-text);
}
.console-theme-popper .theme-item.active .opt-name {
  color: var(--hud-accent);
}
.console-theme-popper .opt-mode {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 999px;
  border: 1px solid var(--hud-line);
  color: var(--hud-muted);
}
.console-theme-popper .opt-desc {
  font-size: 11px;
  color: var(--hud-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.console-theme-popper .opt-check {
  width: 15px;
  height: 15px;
  color: var(--hud-accent);
  flex: none;
}
</style>
