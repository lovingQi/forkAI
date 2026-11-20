<template>
  <div class="panel">
    <p data-testid="hmi-net-preferred">优先：{{ preferredLabel }}</p>
    <p>当前实际在用：{{ actualLabel }}</p>
    <p v-if="status?.restartRequired" class="hint">重启后生效</p>
    <p v-if="status && !status.scanAvailable" class="hint">这台服务器没有 iw，不能扫描热点</p>
    <p v-if="status && !status.netplanAvailable" class="hint">这台服务器没有 netplan，不能保存无线连接</p>
    <p v-if="status && !status.jarvisParamsConfigured" class="hint">未配置 Jarvis 参数目录，不能保存优先模式和 5G 地址</p>
    <div class="row">
      <button type="button" class="hmi-btn" :class="{ on: pane === 'wifi' }" @click="pane = 'wifi'">WiFi</button>
      <button type="button" class="hmi-btn" :class="{ on: pane === '5g' }" @click="pane = '5g'">5G</button>
    </div>

    <template v-if="pane === 'wifi'">
      <p v-if="status && status.wifi.interfaces.length === 0">没有无线网卡</p>
      <p v-else-if="status?.wifi.needPick">有多块无线网卡，请先选择</p>
      <div v-if="status && status.wifi.interfaces.length > 1" class="row">
        <button
          v-for="item in status.wifi.interfaces"
          :key="item.device"
          type="button"
          class="hmi-btn"
          :class="{ on: status.wifi.interface === item.device }"
          :disabled="busy || !status.jarvisParamsConfigured"
          @click="pickWifi(item.device)"
        >
          {{ item.device }}
        </button>
      </div>
      <p v-else-if="status?.wifi.interface">无线网卡：{{ status.wifi.interface }}</p>
      <button type="button" class="hmi-btn" :disabled="!status?.scanAvailable" @click="scan">重新扫描</button>
      <button
        v-for="item in hotspots"
        :key="item.ssid"
        type="button"
        class="hotspot"
        :class="{ on: ssid === item.ssid }"
        @click="chooseHotspot(item)"
      >
        <span>{{ item.ssid }}</span>
        <span>{{ item.security === 'open' ? '开放' : '需要密码' }}</span>
        <span>{{ item.signal }}% {{ item.bars }} 格</span>
        <span v-if="item.inUse">使用中</span>
      </button>
      <input v-if="security === 'wpa'" v-model="password" type="password" :placeholder="passwordHolder" />
      <input v-model="ip" placeholder="IP" />
      <input v-model="netmask" placeholder="子网掩码" />
      <input v-model="gateway" placeholder="网关" />
      <input v-model="dns" placeholder="DNS" />
      <p v-if="status?.wifi.unfinished" class="hint">还没配完</p>
      <div class="row">
        <button type="button" class="hmi-btn" :disabled="wifiWriteDisabled" @click="connect">先连接</button>
        <button type="button" class="hmi-btn primary" :disabled="wifiWriteDisabled" @click="saveStatic">保存固定地址</button>
        <button type="button" class="hmi-btn" :disabled="wifiPriorityDisabled" @click="prefer('wifi')">设为 WiFi 优先</button>
      </div>
    </template>

    <template v-else>
      <p v-if="status && status.fiveg.interfaces.length === 0">没有可选的局域网网卡，不能设为 5G 优先</p>
      <button
        v-for="item in status?.fiveg.interfaces || []"
        :key="item.device"
        type="button"
        class="hotspot"
        :class="{ on: fivegIface === item.device }"
        @click="fivegIface = item.device"
      >
        <span>{{ item.device }}</span>
        <span>{{ item.address || '无地址' }}</span>
      </button>
      <p>网卡地址：{{ fivegAddress || '无' }}</p>
      <input v-model="robotIp" placeholder="5G 对外地址" />
      <div class="row">
        <button type="button" class="hmi-btn" :disabled="fivegWriteDisabled || !fivegIface" @click="saveFivegIface">保存网卡</button>
        <button type="button" class="hmi-btn" :disabled="fivegWriteDisabled || !robotIp" @click="saveRobotIp">保存对外地址</button>
        <button type="button" class="hmi-btn" :disabled="fivegPriorityDisabled" @click="prefer('5g')">设为 5G 优先</button>
      </div>
    </template>

    <input v-model="pingHost" placeholder="要 ping 的 IP" />
    <button type="button" class="hmi-btn" :disabled="!pingIface" @click="ping">测试连通</button>
    <p v-if="pingText">{{ pingText }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useSessionStore } from '@/stores/session'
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
.panel { display: flex; flex-direction: column; gap: 12px; font-size: 18px; }
.row { display: flex; flex-wrap: wrap; gap: 8px; }
.hint { color: var(--hmi-muted); }
.on { background: var(--hmi-accent); color: var(--hmi-accent-text); }
.hotspot, input { min-height: 64px; font-size: 18px; text-align: left; }
.hotspot { display: flex; gap: 16px; align-items: center; border: 0; border-radius: 16px; background: var(--hmi-card); color: var(--hmi-text); padding: 0 16px; }
input { border: 0; border-radius: 16px; background: var(--hmi-card); color: var(--hmi-text); padding: 0 16px; }
</style>
