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
        <div class="sec-meta">
          <h3>无线网卡与热点</h3>
          <p v-if="status && status.wifi.interfaces.length === 0">没有检测到无线网卡</p>
          <p v-else-if="status?.wifi.needPick">检测到多块无线网卡，请先选择</p>
          <div v-else-if="status?.wifi.interface" class="meta-pills">
            <span class="meta-text">当前网卡：<strong class="hmi-mono">{{ status.wifi.interface }}</strong></span>
            <span v-if="wifiMac" data-testid="hmi-net-wifi-mac" class="meta-pill">
              MAC：<strong class="hmi-mono">{{ wifiMac }}</strong>
            </span>
            <span v-if="status.wifi.connectedSsid" class="meta-pill">已连热点：{{ status.wifi.connectedSsid }}</span>
            <span data-testid="hmi-net-live-ip" class="meta-pill" :class="liveIp ? 'accent' : ''">
              当前 IP：<strong class="hmi-mono">{{ liveIp || '未分配' }}</strong>
              <em v-if="currentMethodTag" class="meta-tag">{{ currentMethodTag }}</em>
            </span>
          </div>
        </div>
        <div class="head-actions">
          <button type="button" class="hmi-btn scan-btn" :disabled="submitting !== ''" @click="refresh">
            <HmiIcon name="refresh" :size="18" />
            <span>{{ submitting === 'refresh' ? '刷新中...' : '刷新状态' }}</span>
          </button>
          <button
            type="button"
            class="hmi-btn scan-btn"
            :disabled="!status?.scanAvailable || submitting !== ''"
            @click="scan"
          >
            <HmiIcon name="wifi" :size="18" />
            <span>{{ submitting === 'scan' ? '扫描中...' : '重新扫描' }}</span>
          </button>
        </div>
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
        <div class="field">
          <label class="field-label" for="net-wifi-ssid">WiFi 名称（SSID）</label>
          <input
            id="net-wifi-ssid"
            v-model="ssid"
            data-hmi-kb="ascii"
            class="net-input"
            placeholder="请选择上方热点或输入 WiFi 名称"
          />
        </div>
        <div class="field">
          <span class="field-label">加密方式</span>
          <div class="mini-seg">
            <button
              type="button"
              class="hmi-btn mini-seg-btn"
              :class="{ on: security === 'wpa' }"
              @click="security = 'wpa'"
            >
              WPA 密码
            </button>
            <button
              type="button"
              class="hmi-btn mini-seg-btn"
              :class="{ on: security === 'open' }"
              @click="security = 'open'"
            >
              开放网络
            </button>
          </div>
        </div>
        <div v-if="security === 'wpa'" class="field full">
          <label class="field-label" for="net-wifi-password">WiFi 密码</label>
          <input
            id="net-wifi-password"
            v-model="password"
            type="password"
            class="net-input"
            :placeholder="passwordHolder"
          />
        </div>
      </div>

      <div class="field">
        <span class="field-label">IP 分配方式</span>
        <div class="mode-tabs">
          <button
            type="button"
            data-testid="hmi-net-mode-dhcp"
            class="hmi-btn mode-btn"
            :class="{ on: ipMode === 'auto' }"
            @click="switchIpMode('auto')"
          >
            自动获取（DHCP）
          </button>
          <button
            type="button"
            data-testid="hmi-net-mode-static"
            class="hmi-btn mode-btn"
            :class="{ on: ipMode === 'manual' }"
            @click="switchIpMode('manual')"
          >
            静态 IP（手动配置）
          </button>
        </div>
      </div>

      <div v-if="ipMode === 'auto'" data-testid="hmi-net-dhcp-card" class="dhcp-card">
        <div class="dhcp-head">
          <div>
            <strong>当前分配地址（DHCP）</strong>
            <p class="dhcp-hint">{{ dhcpHint }}</p>
          </div>
          <span class="dhcp-badge" :class="dhcpBadgeTone">{{ dhcpBadgeText }}</span>
        </div>
        <div class="dhcp-grid">
          <div class="dhcp-item">
            <span class="dhcp-label">当前分配 IP</span>
            <strong class="dhcp-val accent hmi-mono">{{ liveIp || '未分配' }}</strong>
          </div>
          <div class="dhcp-item">
            <span class="dhcp-label">子网掩码</span>
            <strong class="dhcp-val hmi-mono">{{ liveNetmask || '—' }}</strong>
          </div>
          <div class="dhcp-item">
            <span class="dhcp-label">默认网关</span>
            <strong class="dhcp-val hmi-mono">{{ liveGateway || '—' }}</strong>
          </div>
          <div class="dhcp-item">
            <span class="dhcp-label">DNS 服务器</span>
            <strong class="dhcp-val hmi-mono">{{ liveDns || '—' }}</strong>
          </div>
        </div>
      </div>

      <div v-else class="form-grid">
        <div class="field">
          <label class="field-label" for="net-wifi-ip">IP 地址</label>
          <input id="net-wifi-ip" v-model="ip" data-hmi-kb="ip" class="net-input hmi-mono" placeholder="例如 192.168.1.50" />
        </div>
        <div class="field">
          <label class="field-label" for="net-wifi-netmask">子网掩码</label>
          <input id="net-wifi-netmask" v-model="netmask" data-hmi-kb="ip" class="net-input hmi-mono" placeholder="例如 255.255.255.0" />
        </div>
        <div class="field">
          <label class="field-label" for="net-wifi-gateway">默认网关</label>
          <input id="net-wifi-gateway" v-model="gateway" data-hmi-kb="ip" class="net-input hmi-mono" placeholder="例如 192.168.1.1" />
        </div>
        <div class="field">
          <label class="field-label" for="net-wifi-dns">DNS 服务器（留空沿用当前）</label>
          <input id="net-wifi-dns" v-model="dns" data-hmi-kb="ip" class="net-input hmi-mono" placeholder="例如 114.114.114.114，留空沿用" />
        </div>
      </div>

      <p v-if="status?.wifi.unfinished" class="warn-text">当前仅完成临时自动地址连接，还没保存最终配置</p>

      <div v-if="ipMode === 'auto'" class="action-row two">
        <button type="button" class="hmi-btn primary" :disabled="wifiWriteDisabled" @click="saveDhcp">
          {{ submitting === 'save-dhcp' ? '正在连接并获取 IP...' : '保存自动获取（DHCP）' }}
        </button>
        <button type="button" class="hmi-btn" :disabled="wifiPriorityDisabled" @click="prefer('wifi')">
          设为 WiFi 优先
        </button>
      </div>
      <div v-else class="action-row">
        <button type="button" class="hmi-btn" :disabled="wifiWriteDisabled" @click="connect">
          {{ submitting === 'connect' ? '正在连接获取...' : '先连接获取参数' }}
        </button>
        <button type="button" class="hmi-btn primary" :disabled="wifiWriteDisabled" @click="saveStatic">
          {{ submitting === 'save-static' ? '正在保存...' : '保存固定地址' }}
        </button>
        <button type="button" class="hmi-btn" :disabled="wifiPriorityDisabled" @click="prefer('wifi')">
          设为 WiFi 优先
        </button>
      </div>
    </section>

    <section v-else class="section hmi-panel">
      <div class="sec-head">
        <div class="sec-meta">
          <h3>5G 局域网网卡</h3>
          <p v-if="status && status.fiveg.interfaces.length === 0">没有可选的局域网网卡，不能设为 5G 优先</p>
          <div v-else class="meta-pills">
            <span class="meta-text">网卡地址：<strong class="hmi-mono">{{ fivegAddress || '无' }}</strong></span>
            <span v-if="fivegMac" data-testid="hmi-net-fiveg-mac" class="meta-pill">
              MAC：<strong class="hmi-mono">{{ fivegMac }}</strong>
            </span>
          </div>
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
          <span v-if="item.mac" class="hs-sec hmi-mono">{{ item.mac }}</span>
          <span class="hs-pct hmi-mono">{{ item.address || '无地址' }}</span>
        </button>
      </div>

      <div class="field">
        <label class="field-label" for="net-fiveg-robot-ip">5G 对外地址（robot_ip）</label>
        <input id="net-fiveg-robot-ip" v-model="robotIp" data-hmi-kb="ip" class="net-input hmi-mono" placeholder="5G 对外地址" />
      </div>

      <div class="action-row">
        <button type="button" class="hmi-btn" :disabled="fivegWriteDisabled || !fivegIface" @click="saveFivegIface">保存网卡</button>
        <button type="button" class="hmi-btn primary" :disabled="fivegWriteDisabled || !robotIp" @click="saveRobotIp">保存对外地址</button>
        <button type="button" class="hmi-btn" :disabled="fivegPriorityDisabled" @click="prefer('5g')">设为 5G 优先</button>
      </div>
    </section>

    <section class="section hmi-panel">
      <h3>连通性测试（Ping）</h3>
      <div class="ping-row">
        <div class="field">
          <label class="field-label" for="net-ping-host">目标 IP 地址</label>
          <input id="net-ping-host" v-model="pingHost" data-hmi-kb="ip" class="net-input hmi-mono" placeholder="要 ping 的 IP" />
        </div>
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
const ipMode = ref<'auto' | 'manual'>('auto')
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
const formReady = ref(false)
const submitting = ref<'' | 'refresh' | 'scan' | 'connect' | 'save-dhcp' | 'save-static'>('')

const flowBusy = computed(() => session.flowStatus === 'running' || session.flowStatus === 'paused')
const busy = computed(() => flowBusy.value || Boolean(status.value?.busy) || submitting.value !== '')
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
const liveIp = computed(() => status.value?.wifi.liveIp || (status.value?.wifi.method === 'auto' ? status.value?.wifi.ip || '' : ''))
const liveNetmask = computed(() => status.value?.wifi.liveNetmask || (status.value?.wifi.method === 'auto' ? status.value?.wifi.netmask || '' : ''))
const liveGateway = computed(() => status.value?.wifi.liveGateway || (status.value?.wifi.method === 'auto' ? status.value?.wifi.gateway || '' : ''))
const liveDns = computed(() => status.value?.wifi.liveDns || (status.value?.wifi.method === 'auto' ? status.value?.wifi.dns || '' : ''))
const currentMethodTag = computed(() => {
  const wifi = status.value?.wifi
  if (!wifi || !liveIp.value) return ''
  if (wifi.method === 'auto') return 'DHCP'
  if (wifi.method === 'manual') return '静态 IP'
  if (wifi.liveDynamic) return '系统 DHCP'
  return '当前生效'
})
const dhcpBadgeText = computed(() => {
  const wifi = status.value?.wifi
  if (!wifi) return '读取中'
  if (wifi.method === 'auto' && !wifi.unfinished) return liveIp.value ? '已启用 DHCP' : '等待分配'
  if (wifi.method === 'manual') return '待切换为 DHCP'
  if (wifi.liveDynamic && liveIp.value) return '系统 DHCP'
  return liveIp.value ? '当前网卡地址' : '未分配'
})
const dhcpBadgeTone = computed(() => {
  const wifi = status.value?.wifi
  if (!wifi) return 'muted'
  if (wifi.method === 'auto' && !wifi.unfinished && liveIp.value) return 'ok'
  if (wifi.method === 'manual') return 'warn'
  return liveIp.value ? 'ok' : 'muted'
})
const dhcpHint = computed(() => {
  const wifi = status.value?.wifi
  if (!wifi) return '无需手动填写 IP，由路由器自动分配'
  if (wifi.method === 'manual') return '当前已保存为静态 IP，点击下方「保存自动获取（DHCP）」后将切换为自动分配并更新 IP'
  if (wifi.method === 'auto' && !wifi.unfinished) {
    return liveIp.value ? '当前已使用 DHCP 自动分配，无需手动配置 IP 参数' : '已启用 DHCP，正在等待路由器分配 IP，可稍后点「刷新状态」'
  }
  return '由路由器自动分配 IP、子网掩码、网关和 DNS，保存后立即生效'
})
const passwordHolder = computed(() =>
  status.value?.wifi.hasPassword && status.value.wifi.ssid === ssid.value ? '已保存密码，留空沿用原密码' : '请输入 WiFi 密码'
)
const wifiWriteDisabled = computed(() => busy.value || !status.value?.netplanAvailable || Boolean(status.value?.wifi.needPick))
const wifiPriorityDisabled = computed(
  () =>
    wifiWriteDisabled.value ||
    !status.value?.wifi.method ||
    Boolean(status.value?.wifi.unfinished) ||
    !status.value?.jarvisParamsConfigured
)
const wifiMac = computed(() => {
  const wifi = status.value?.wifi
  if (!wifi) return ''
  return wifi.mac || wifi.interfaces.find((item) => item.device === wifi.interface)?.mac || ''
})
const fivegWriteDisabled = computed(() => busy.value || !status.value?.jarvisParamsConfigured)
const fivegPriorityDisabled = computed(() => fivegWriteDisabled.value || !status.value?.fiveg.interface || !status.value?.fiveg.robotIp)
const fivegAddress = computed(() => status.value?.fiveg.interfaces.find((item) => item.device === fivegIface.value)?.address || '')
const fivegMac = computed(
  () => status.value?.fiveg.interfaces.find((item) => item.device === fivegIface.value)?.mac || status.value?.fiveg.mac || ''
)
const pingIface = computed(() => (pane.value === 'wifi' ? status.value?.wifi.interface || '' : fivegIface.value))

function fail(error: any) {
  const data = error?.response?.data || {}
  const code = data.error
  const detail = typeof data.detail === 'string' ? data.detail.trim() : ''
  const text: Record<string, string> = {
    busy: '任务执行中，不能修改网络',
    locked: '请先解锁设置',
    jarvis_params_unconfigured: '未配置 Jarvis 参数目录',
    iw_missing: '没有 iw，不能扫描',
    netplan_missing: '没有 netplan，不能保存无线连接',
    wifi_nic_required: '请先选择无线网卡',
    no_wifi_device: '没有无线网卡',
    ssid_not_allowed: '请先选择或输入 WiFi 名称',
    not_static: '请先保存 WiFi 配置',
    wifi_not_saved: '请先保存 WiFi 配置',
    fiveg_incomplete: '请先保存 5G 网卡和对外地址',
    connect_failed: '没有连上或未获取到 IP，已恢复原来的配置',
    command_failed: '网络命令执行失败',
    invalid_params: '参数不正确，请检查填写内容'
  }
  const base = text[code] || '操作失败'
  ElMessage.error(detail ? `${base}：${detail}` : base)
}

async function load(options: { syncForm?: boolean } = {}) {
  status.value = await getNetwork()
  const wifi = status.value.wifi
  const shouldSync = Boolean(options.syncForm) || !formReady.value
  if (shouldSync) {
    ssid.value = wifi.ssid || ssid.value
    ip.value = wifi.ip || wifi.liveIp || ''
    netmask.value = wifi.netmask || wifi.liveNetmask || ''
    gateway.value = wifi.gateway || wifi.liveGateway || ''
    dns.value = wifi.dns || wifi.liveDns || ''
    if (wifi.method === 'auto') {
      ipMode.value = 'auto'
    } else if (wifi.method === 'manual') {
      ipMode.value = 'manual'
    } else if (wifi.liveDynamic || !wifi.liveIp) {
      ipMode.value = 'auto'
    } else {
      ipMode.value = 'manual'
    }
    if (wifi.method !== null) {
      security.value = wifi.hasPassword ? 'wpa' : 'open'
    } else if (!formReady.value) {
      security.value = 'wpa'
    }
    formReady.value = true
  }
  fivegIface.value = status.value.fiveg.interface || fivegIface.value || status.value.fiveg.interfaces[0]?.device || ''
  robotIp.value = status.value.fiveg.robotIp
  if (!paneReady.value && status.value.preferred) pane.value = status.value.preferred
  paneReady.value = true
}

function switchIpMode(next: 'auto' | 'manual') {
  ipMode.value = next
  if (next === 'manual' && !ip.value && liveIp.value) {
    ip.value = liveIp.value
    netmask.value = netmask.value || liveNetmask.value
    gateway.value = gateway.value || liveGateway.value
    dns.value = dns.value || liveDns.value
  }
}

function chooseHotspot(item: WifiHotspot) {
  ssid.value = item.ssid
  security.value = item.security
  password.value = ''
}

async function refresh() {
  submitting.value = 'refresh'
  try {
    await load()
  } catch (error) {
    fail(error)
  } finally {
    submitting.value = ''
  }
}

async function scan() {
  submitting.value = 'scan'
  try {
    hotspots.value = await scanWifi()
  } catch (error) {
    fail(error)
  } finally {
    submitting.value = ''
  }
}

async function pickWifi(iface: string) {
  try {
    await setWifiInterface(iface)
    await load({ syncForm: true })
  } catch (error) {
    fail(error)
  }
}

async function connect() {
  submitting.value = 'connect'
  try {
    const lease = await connectWifi({ ssid: ssid.value, password: password.value, security: security.value })
    ip.value = lease.ip
    netmask.value = lease.netmask
    gateway.value = lease.gateway
    dns.value = lease.dns
    startedProbe.value = true
    await load()
    ElMessage.success(lease.ip ? `已连接，获取到参考 IP：${lease.ip}` : '已连接，已填入网络参数')
  } catch (error) {
    fail(error)
    await load().catch(() => undefined)
  } finally {
    submitting.value = ''
  }
}

async function saveDhcp() {
  submitting.value = 'save-dhcp'
  try {
    const res = await saveWifi({
      ssid: ssid.value,
      password: password.value,
      security: security.value,
      method: 'auto'
    })
    startedProbe.value = false
    password.value = ''
    await load({ syncForm: true })
    const assigned = res.ip || liveIp.value
    ElMessage.success(assigned ? `DHCP 已生效，当前分配 IP：${assigned}` : 'DHCP 自动获取已生效')
  } catch (error) {
    fail(error)
    await load().catch(() => undefined)
  } finally {
    submitting.value = ''
  }
}

async function saveStatic() {
  submitting.value = 'save-static'
  try {
    await saveWifi({
      ssid: ssid.value,
      password: password.value,
      security: security.value,
      method: 'manual',
      ip: ip.value,
      netmask: netmask.value,
      gateway: gateway.value,
      dns: dns.value
    })
    startedProbe.value = false
    password.value = ''
    await load({ syncForm: true })
    ElMessage.success('固定地址已生效')
  } catch (error) {
    fail(error)
  } finally {
    submitting.value = ''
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
  load({ syncForm: true }).catch((error) => fail(error))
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
  gap: 16px;
}

.section h3 {
  margin: 0;
  font-size: 18px;
  font-weight: 800;
}

.sec-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.sec-meta {
  min-width: 0;
  flex: 1;
}

.sec-head p {
  margin: 4px 0 0;
  font-size: 15px;
  color: var(--hmi-muted);
}

.meta-pills {
  margin-top: 8px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  font-size: 15px;
  color: var(--hmi-muted);
}

.meta-text strong {
  color: var(--hmi-text);
}

.meta-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 12px;
  border-radius: 999px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-text-2);
  font-size: 14px;
  font-weight: 600;
}

.meta-pill.accent {
  background: var(--hmi-accent-soft);
  border-color: var(--hmi-accent-border);
  color: var(--hmi-accent);
}

.meta-tag {
  font-style: normal;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--hmi-surface-2);
  color: var(--hmi-text-2);
  font-size: 12px;
  font-weight: 700;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.scan-btn {
  min-height: 52px;
  padding: 0 18px;
  font-size: 16px;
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
  gap: 12px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.field.full {
  grid-column: 1 / -1;
}

.field-label {
  font-size: 15px;
  font-weight: 700;
  color: var(--hmi-text-2);
  padding-left: 2px;
}

.net-input {
  min-height: 58px;
  padding: 0 16px;
  border-radius: 14px;
  font-size: 18px;
  width: 100%;
  box-sizing: border-box;
}

.mini-seg {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.mini-seg-btn {
  min-height: 58px;
  padding: 0 12px;
  font-size: 16px;
}

.mode-tabs {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.mode-btn {
  min-height: 56px;
  font-size: 17px;
}

.dhcp-card {
  padding: 16px 18px;
  border-radius: 16px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.dhcp-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.dhcp-head strong {
  font-size: 16px;
  font-weight: 800;
  color: var(--hmi-text);
}

.dhcp-hint {
  margin: 4px 0 0;
  font-size: 14px;
  color: var(--hmi-muted);
}

.dhcp-badge {
  flex-shrink: 0;
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 700;
  background: var(--hmi-surface-inset);
  color: var(--hmi-muted);
}

.dhcp-badge.ok {
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.dhcp-badge.warn {
  background: var(--hmi-warn-soft);
  color: var(--hmi-warn);
}

.dhcp-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.dhcp-item {
  padding: 12px 16px;
  border-radius: 14px;
  background: var(--hmi-surface-inset);
  border: 1px solid var(--hmi-line);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.dhcp-label {
  font-size: 13px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.dhcp-val {
  font-size: 20px;
  font-weight: 800;
  color: var(--hmi-text);
}

.dhcp-val.accent {
  color: var(--hmi-accent);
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

.action-row.two {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.ping-row {
  display: grid;
  grid-template-columns: 1fr 180px;
  gap: 12px;
  align-items: end;
}

.ping-btn {
  min-height: 58px;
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
