import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { useTraceStore } from '@/stores/trace'
import { useHmiStore } from '@/hmi/stores/hmi'

/** 首页空闲、没有任务、没有语音浮层、没有急停/定位丢失/避障告警，且超过设定秒数无人触摸时进入待机。 */
export function useIdleTimer() {
  const idle = ref(false)
  const route = useRoute()
  const hmi = useHmiStore()
  const session = useSessionStore()
  const robot = useRobotStore()
  const consoleStore = useConsoleStore()
  const trace = useTraceStore()
  let last = Date.now()
  let timer = 0

  function poke() {
    last = Date.now()
  }

  function busy() {
    const flow = session.flowStatus === 'running' || session.flowStatus === 'paused'
    const voice = trace.mission?.status === 'running' || trace.mission?.status === 'paused'
    const hasActiveFault = robot.connected && robot.faults.active.length > 0
    const alert =
      !!consoleStore.status?.estopLatched ||
      robot.alarm === 'estop' ||
      robot.alarm === 'lost' ||
      robot.alarm === 'stuck' ||
      hasActiveFault ||
      Boolean(session.activeFailure)
    return flow || voice || alert || hmi.voiceOpen || hmi.faultDrawerOpen
  }

  watch(
    () => [
      robot.alarm,
      robot.faults.active.length,
      consoleStore.status?.estopLatched,
      session.flowStatus,
      session.activeFailure?.occurredAt ?? 0,
      trace.mission?.status,
      hmi.voiceOpen,
      hmi.faultDrawerOpen
    ],
    () => {
      if (busy()) {
        idle.value = false
        poke()
      }
    }
  )

  onMounted(() => {
    window.addEventListener('pointerdown', poke, true)
    timer = window.setInterval(() => {
      if (route.name !== 'hmi-home' || busy()) {
        idle.value = false
        return
      }
      const wait = hmi.settings.idleSeconds
      if (wait > 0 && Date.now() - last >= wait * 1000) idle.value = true
    }, 1000)
  })

  onBeforeUnmount(() => {
    window.removeEventListener('pointerdown', poke, true)
    window.clearInterval(timer)
  })

  return { idle, poke }
}
