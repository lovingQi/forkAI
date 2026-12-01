<template>
  <div class="panel">
    <div class="overview">
      <div class="ov-card hmi-card">
        <span class="ov-label">优先模式</span>
        <strong data-testid="hmi-net-preferred" class="ov-val">{{ preferredLabel }}</strong>
      </div>
      <div class="ov-card hmi-card">
        <span class="ov-label">当前实际在用</span>
        <strong class="ov-val accent">{{ actualLabel }}</strong>
      </div>
    </div>

    <div v-if="notices.length" class="notice-stack">
      <div v-for="(note, idx) in notices" :key="idx" class="notice-bar" :class="note.tone">
        <HmiIcon name="alert" :size="18" />
        <span>{{ note.text }}</span>
      </div>
    </div>

    <div class="seg-tabs">
      <button type="button" class="hmi-btn tab-btn" :class="{ on: pane === 'wifi' }" @click="pane = 'wifi'">
        <HmiIcon name="wifi" :size="20" />
        <span>WiFi</span>
      </button>
      <button type="button" class="hmi-btn tab-btn" :class="{ on: pane === '5g' }" @click="pane = '5g'">
        <HmiIcon name="signal" :size="20" />
        <span>5G</span>
      </button>
    </div>

    <section v-if="pane === 'wifi'" class="section hmi-panel">
      <div class="sec-head">
        <div>
          <h3>无线网卡与热点</h3>
          <p v-if="status && status.wifi.interfaces.length === 0">没有检测到无线网卡</p>
          <p v-else-if="status?.wifi.needPick">检测到多块无线网卡，请先选择</p>
          <p v-else-if="status?.wifi.interface">当前网卡：<span class="hmi-mono">{{ status.wifi.interface }}</span></p>
        </div>
        <button type="button" class="hmi-btn scan-btn" :disabled="!status?.scanAvailable" @click="scan">
          <HmiIcon name="refresh" :size="18" />
          <span>重新扫描</span>
        </button>
      </div>

      <div v-if="status && status.wifi.interfaces.length > 1" class="nic-row">
        <button
          v-for="item in status.wifi.interfaces"
          :key="item.device"
          type="button"
          class="hmi-btn hmi-mono"
          :class="{ on: status.wifi.interface === item.device }"
          :disabled="busy || !status.jarvisParamsConfigured"
          @click="pickWifi(item.device)"
        >
          {{ item.device }}
        </button>
      </div>

      <div v-if="hotspots.length" class="hotspot-list">
        <button
          v-for="item in hotspots"
          :key="item.ssid"
          type="button"
          class="hotspot"
          :class="{ on: ssid === item.ssid }"
          @click="chooseHotspot(item)"
        >
          <svg class="sig-bars" viewBox="0 0 22 18" aria-hidden="true">
            <rect x="1" y="13" width="3.5" height="4" rx="1" :opacity="item.bars >= 1 ? 1 : 0.22" fill="currentColor" />
            <rect x="6.5" y="9.5" width="3.5" height="7.5" rx="1" :opacity="item.bars >= 2 ? 1 : 0.22" fill="currentColor" />
            <rect x="12" y="5.5" width="3.5" height="11.5" rx="1" :opacity="item.bars >= 3 ? 1 : 0.22" fill="currentColor" />
            <rect x="17.5" y="1.5" width="3.5" height="15.5" rx="1" :opacity="item.bars >= 4 ? 1 : 0.22" fill="currentColor" />
          </svg>
          <span class="hs-ssid">{{ item.ssid }}</span>
          <span v-if="item.inUse" class="hs-badge ok">使用中</span>
          <span class="hs-sec">
            <HmiIcon v-if="item.security !== 'open'" name="lock" :size="15" />
            <span>{{ item.security === 'open' ? '开放' : 'WPA' }}</span>
          </span>
          <span class="hs-pct hmi-num">{{ item.signal }}%</span>
        </button>
      </div>

      <div class="form-grid">
        <input
          v-if="security === 'wpa'"
          v-model="password"
          type="password"
          class="net-input full"
          :placeholder="passwordHolder"
        />
        <input v-model="ip" class="net-input hmi-mono" placeholder="IP" />
        <input v-model="netmask" class="net-input hmi-mono" placeholder="子网掩码" />
        <input v-model="gateway" class="net-input hmi-mono" placeholder="网关" />
        <input v-model="dns" class="net-input hmi-mono" placeholder="DNS" />
      </div>

      <p v-if="status?.wifi.unfinished" class="warn-text">当前仅完成临时自动地址连接，还没配完固定地址</p>

      <div class="action-row">
        <button type="button" class="hmi-btn" :disabled="wifiWriteDisabled" @click="connect">先连接</button>
        <button type="button" class="hmi-btn primary" :disabled="wifiWriteDisabled" @click="saveStatic">保存固定地址</button>
        <button type="button" class="hmi-btn" :disabled="wifiPriorityDisabled" @click="prefer('wifi')">设为 WiFi 优先</button>
      </div>
    </section>

    <section v-else class="section hmi-panel">
      <div class="sec-head">
        <div>
          <h3>5G 局域网网卡</h3>
          <p v-if="status && status.fiveg.interfaces.length === 0">没有可选的局域网网卡，不能设为 5G 优先</p>
          <p v-else>网卡地址：<span class="hmi-mono">{{ fivegAddress || '无' }}</span></p>
        </div>
      </div>

      <div v-if="status?.fiveg.interfaces.length" class="hotspot-list">
        <button
          v-for="item in status.fiveg.interfaces"
          :key="item.device"
          type="button"
          class="hotspot"
          :class="{ on: fivegIface === item.device }"
          @click="fivegIface = item.device"
        >
          <HmiIcon name="signal" :size="20" />
          <span class="hs-ssid hmi-mono">{{ item.device }}</span>
          <span class="hs-pct hmi-mono">{{ item.address || '无地址' }}</span>
        </button>
      </div>

      <input v-model="robotIp" class="net-input hmi-mono" placeholder="5G 对外地址" />

      <div class="action-row">
        <button type="button" class="hmi-btn" :disabled="fivegWriteDisabled || !fivegIface" @click="saveFivegIface">保存网卡</button>
        <button type="button" class="hmi-btn primary" :disabled="fivegWriteDisabled || !robotIp" @click="saveRobotIp">保存对外地址</button>
        <button type="button" class="hmi-btn" :disabled="fivegPriorityDisabled" @click="prefer('5g')">设为 5G 优先</button>
      </div>
    </section>

    <section class="section hmi-panel">
      <h3>连通性测试（Ping）</h3>
      <div class="ping-row">
        <input v-model="pingHost" class="net-input hmi-mono" placeholder="要 ping 的 IP" />
        <button type="button" class="hmi-btn primary ping-btn" :disabled="!pingIface" @click="ping">测试连通</button>
      </div>
      <p v-if="pingText" class="ping-res hmi-num" :class="pingOk ? 'ok' : 'danger'">{{ pingText }}</p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useSessionStore } from '@/stores/session'
import HmiIcon from '@/hmi/components/HmiIcon.vue'
import {
  cancelWifi,
  connectWifi,
  getNetwork,
  pingNetwork,
  saveWifi,
  scanWifi,
  setFivegAddress,
  setFivegInterface,
  setNetworkPriority,
  setWifiInterface,
  type NetworkStatus,
  type WifiHotspot
} from '@/hmi/api/hmi'

const session = useSessionStore()
const status = ref<NetworkStatus | null>(null)
const pane = ref<'wifi' | '5g'>('wifi')
const hotspots = ref<WifiHotspot[]>([])
const ssid = ref('')
const security = ref<'open' | 'wpa'>('wpa')
const password = ref('')
const ip = ref('')
const netmask = ref('')
const gateway = ref('')
const dns = ref('')
const fivegIface = ref('')
const robotIp = ref('')
const pingHost = ref('')
const pingText = ref('')
const pingOk = ref(false)
const startedProbe = ref(false)
const paneReady = ref(false)

const flowBusy = computed(() => session.flowStatus === 'running' || session.flowStatus === 'paused')
const busy = computed(() => flowBusy.value || Boolean(status.value?.busy))
const preferredLabel = computed(() => (status.value?.preferred === '5g' ? '5G' : status.value?.preferred === 'wifi' ? 'WiFi' : '未设置'))
const actualLabel = computed(() => {
  if (status.value?.actual === 'wifi') return '无线'
  if (status.value?.actual === '5g') return '5G'
  return '未能判断'
})
const notices = computed(() => {
  const list: Array<{ text: string; tone: 'warn' | 'muted' }> = []
  if (status.value?.restartRequired) list.push({ text: '优先模式与当前实际在用不一致，重启后生效', tone: 'warn' })
  if (status.value && !status.value.scanAvailable) list.push({ text: '这台服务器没有 iw，不能扫描热点', tone: 'muted' })
  if (status.value && !status.value.netplanAvailable) list.push({ text: '这台服务器没有 netplan，不能保存无线连接', tone: 'muted' })
  if (status.value && !status.value.jarvisParamsConfigured) {
    list.push({ text: '未配置 Jarvis 参数目录，不能保存优先模式和 5G 地址', tone: 'muted' })
  }
  return list
})
const passwordHolder = computed(() => (status.value?.wifi.hasPassword && status.value.wifi.ssid === ssid.value ? '已设置' : '密码'))
const wifiWriteDisabled = computed(() => busy.value || !status.value?.netplanAvailable || Boolean(status.value?.wifi.needPick))
const wifiPriorityDisabled = computed(() => wifiWriteDisabled.value || status.value?.wifi.method !== 'manual' || !status.value?.jarvisParamsConfigured)
const fivegWriteDisabled = computed(() => busy.value || !status.value?.jarvisParamsConfigured)
const fivegPriorityDisabled = computed(() => fivegWriteDisabled.value || !status.value?.fiveg.interface || !status.value?.fiveg.robotIp)
const fivegAddress = computed(() => status.value?.fiveg.interfaces.find((item) => item.device === fivegIface.value)?.address || '')
const pingIface = computed(() => (pane.value === 'wifi' ? status.value?.wifi.interface || '' : fivegIface.value))

function fail(error: any) {
  const code = error?.response?.data?.error
  const text: Record<string, string> = {
    busy: '任务执行中，不能修改网络',
    locked: '请先解锁设置',
    jarvis_params_unconfigured: '未配置 Jarvis 参数目录',
    iw_missing: '没有 iw，不能扫描',
    netplan_missing: '没有 netplan，不能保存无线连接',
    wifi_nic_required: '请先选择无线网卡',
    no_wifi_device: '没有无线网卡',
    not_static: '请先保存固定地址',
    fiveg_incomplete: '请先保存 5G 网卡和对外地址',
    connect_failed: '没有连上，已恢复原来的配置',
    invalid_params: '参数不正确'
  }
  ElMessage.error(text[code] || '操作失败')
}

async function load() {
  status.value = await getNetwork()
  const wifi = status.value.wifi
  ssid.value = wifi.ssid || ssid.value
  ip.value = wifi.ip
  netmask.value = wifi.netmask
  gateway.value = wifi.gateway
  dns.value = wifi.dns
  security.value = wifi.hasPassword ? 'wpa' : wifi.ssid ? 'open' : security.value
  fivegIface.value = status.value.fiveg.interface || fivegIface.value || status.value.fiveg.interfaces[0]?.device || ''
  robotIp.value = status.value.fiveg.robotIp
  if (!paneReady.value && status.value.preferred) pane.value = status.value.preferred
  paneReady.value = true
}

function chooseHotspot(item: WifiHotspot) {
  ssid.value = item.ssid
  security.value = item.security
  password.value = ''
}

async function scan() {
  try {
    hotspots.value = await scanWifi()
  } catch (error) {
    fail(error)
  }
}

async function pickWifi(iface: string) {
  try {
    await setWifiInterface(iface)
    await load()
  } catch (error) {
    fail(error)
  }
}

async function connect() {
  try {
    const lease = await connectWifi({ ssid: ssid.value, password: password.value, security: security.value })
    ip.value = lease.ip
    netmask.value = lease.netmask
    gateway.value = lease.gateway
    dns.value = lease.dns
    startedProbe.value = true
    await load()
  } catch (error) {
    fail(error)
    await load().catch(() => undefined)
  }
}

async function saveStatic() {
  try {
    await saveWifi({
      ssid: ssid.value,
      password: password.value,
      security: security.value,
      ip: ip.value,
      netmask: netmask.value,
      gateway: gateway.value,
      dns: dns.value
    })
    startedProbe.value = false
    password.value = ''
    await load()
    ElMessage.success('固定地址已生效')
  } catch (error) {
    fail(error)
  }
}

async function saveFivegIface() {
  try {
    await setFivegInterface(fivegIface.value)
    await load()
  } catch (error) {
    fail(error)
  }
}

async function saveRobotIp() {
  try {
    await setFivegAddress(robotIp.value)
    await load()
  } catch (error) {
    fail(error)
  }
}

async function prefer(mode: 'wifi' | '5g') {
  try {
    await setNetworkPriority(mode)
    await load()
    ElMessage.success('重启后生效')
  } catch (error) {
    fail(error)
  }
}

async function ping() {
  pingText.value = ''
  try {
    const result = await pingNetwork(pingIface.value, pingHost.value)
    pingOk.value = !!result.ok
    pingText.value = result.ok ? `通，收到 ${result.received} 次` : `不通，收到 ${result.received} 次`
  } catch (error) {
    fail(error)
  }
}

onMounted(() => {
  load().catch((error) => fail(error))
})

onBeforeUnmount(() => {
  if (startedProbe.value) cancelWifi().catch(() => undefined)
})
</script>

<style scoped>
.panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.overview {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.ov-card {
  padding: 16px 20px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.ov-label {
  font-size: 14px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.ov-val {
  font-size: 24px;
  font-weight: 800;
}

.ov-val.accent {
  color: var(--hmi-accent);
}

.notice-stack {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.notice-bar {
  padding: 12px 16px;
  border-radius: 14px;
  font-size: 15px;
  font-weight: 600;
  display: flex;
  align-items: center;
  gap: 10px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-muted);
}

.notice-bar.warn {
  background: var(--hmi-warn-soft);
  border-color: var(--hmi-warn);
  color: var(--hmi-warn);
}

.seg-tabs {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.tab-btn {
  min-height: 60px;
}

.section {
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.section h3 {
  margin: 0;
  font-size: 18px;
  font-weight: 800;
}

.sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.sec-head p {
  margin: 4px 0 0;
  font-size: 15px;
  color: var(--hmi-muted);
}

.scan-btn {
  min-height: 54px;
  padding: 0 20px;
}

.nic-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.hotspot-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.hotspot {
  flex-shrink: 0;
  min-height: 64px;
  padding: 0 18px;
  border-radius: 16px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 18px;
  font-weight: 700;
  display: flex;
  align-items: center;
  gap: 14px;
  cursor: pointer;
  text-align: left;
  box-shadow: var(--hmi-chamfer);
}

.hotspot.on {
  background: linear-gradient(135deg, var(--hmi-accent) 0%, var(--hmi-accent-2) 100%);
  border-color: transparent;
  color: var(--hmi-accent-text);
}

.sig-bars {
  width: 22px;
  height: 18px;
  color: var(--hmi-accent);
  flex-shrink: 0;
}

.hotspot.on .sig-bars {
  color: currentColor;
}

.hs-ssid {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hs-badge.ok {
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
  font-size: 13px;
}

.hotspot.on .hs-badge.ok {
  background: rgba(255, 255, 255, 0.2);
  color: #ffffff;
}

.hs-sec {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 14px;
  color: var(--hmi-muted);
}

.hs-pct {
  font-size: 16px;
  color: var(--hmi-muted);
}

.hotspot.on .hs-sec,
.hotspot.on .hs-pct {
  color: rgba(255, 255, 255, 0.88);
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.net-input {
  min-height: 60px;
  padding: 0 16px;
  border-radius: 14px;
  font-size: 18px;
}

.net-input.full {
  grid-column: 1 / -1;
}

.warn-text {
  margin: 0;
  color: var(--hmi-warn);
  font-size: 15px;
  font-weight: 700;
}

.action-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.ping-row {
  display: grid;
  grid-template-columns: 1fr 180px;
  gap: 12px;
}

.ping-btn {
  min-height: 60px;
}

.ping-res {
  margin: 0;
  padding: 10px 16px;
  border-radius: 12px;
  font-size: 17px;
  font-weight: 700;
}

.ping-res.ok {
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.ping-res.danger {
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
}
</style>
