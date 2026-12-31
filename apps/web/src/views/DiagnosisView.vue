<template>
  <div class="soon">
    <span class="soon-badge">规划中</span>
    <h1>故障诊断</h1>
    <p>即将上线。故障列表、部件自检和诊断包导出在接入 rosbridge 之后提供。AI 分析交给外部日志分析项目。</p>
  </div>
</template>

<style scoped>
.soon {
  height: 100%;
  display: grid;
  place-items: center;
  align-content: center;
  text-align: center;
  padding: 24px;
  gap: 8px;
}
.soon-badge {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--hud-line-strong);
  background: var(--hud-accent-soft);
  color: var(--hud-accent);
}
h1 { margin: 0; color: var(--hud-text); }
p { margin: 0; color: var(--hud-muted); max-width: 36em; line-height: 1.6; }
</style>
