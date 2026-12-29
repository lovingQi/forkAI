import { defineStore } from 'pinia'
import { getTrace, type Mission, type TraceEntry, type TraceMetric } from '@/api/trace'

const MAX = 500
const MAX_METRICS = 48

export const useTraceStore = defineStore('trace', {
  state: () => ({
    entries: [] as TraceEntry[],
    metrics: [] as TraceEntry[],
    mission: null as Mission | null,
    hudVisible: true
  }),
  getters: {
    caption(state): TraceEntry | null {
      // 任务处于 waiting（等待确认/追问）期间，持续锁定当前任务的 ASK 明细，
      // 防止被同毫秒的「唤醒窗口已武装」或其它状态通知一闪顶掉
      if (state.mission?.status === 'waiting') {
        const tid = state.mission.traceId
        for (let i = state.entries.length - 1; i >= 0; i--) {
          const e = state.entries[i]
          if (e.cat === 'ASK' && (!tid || e.traceId === tid)) return e
        }
        const waitingStep = state.mission.steps?.find((s) => s.status === 'waiting' && s.note)
        if (waitingStep?.note) {
          return {
            id: -1,
            ts: state.mission.startedTs || Date.now(),
            traceId: tid || null,
            cat: 'ASK',
            msg: waitingStep.note,
            status: 'warn'
          }
        }
      }
      for (let i = state.entries.length - 1; i >= 0; i--) {
        if (state.entries[i].cat !== 'OBS') return state.entries[i]
      }
      return null
    },
    metricSeries(state): { cat: string; kind: string; ms: number; ok: boolean }[] {
      const out: { cat: string; kind: string; ms: number; ok: boolean }[] = []
      const source = state.metrics.length ? state.metrics : state.entries
      for (const e of source) {
        const kind = e.data?.metric?.kind
        const ms = e.data?.metric?.ms
        if ((kind === 'asr' || kind === 'llm' || kind === 'tts') && typeof ms === 'number') {
          out.push({
            cat: e.cat,
            kind,
            ms,
            ok: e.data?.metric?.ok !== false && e.status !== 'fail'
          })
        }
      }
      return out.slice(-24)
    }
  },
  actions: {
    _pushMetric(entry: TraceEntry) {
      const kind = entry?.data?.metric?.kind
      const ms = entry?.data?.metric?.ms
      if ((kind !== 'asr' && kind !== 'llm' && kind !== 'tts') || typeof ms !== 'number') return
      if (this.metrics.some((e) => e.id === entry.id)) return
      this.metrics.push(entry)
      this.metrics.sort((a, b) => a.id - b.id)
      if (this.metrics.length > MAX_METRICS) {
        this.metrics.splice(0, this.metrics.length - MAX_METRICS)
      }
    },
    lastMetric(kind: TraceMetric['kind']): TraceEntry | null {
      for (let i = this.metrics.length - 1; i >= 0; i--) {
        if (this.metrics[i].data?.metric?.kind === kind) return this.metrics[i]
      }
      for (let i = this.entries.length - 1; i >= 0; i--) {
        if (this.entries[i].data?.metric?.kind === kind) return this.entries[i]
      }
      return null
    },
    onTrace(entry: TraceEntry) {
      if (!entry || typeof entry.id !== 'number') return
      this._pushMetric(entry)
      if (this.entries.some((e) => e.id === entry.id)) return
      this.entries.push(entry)
      this.entries.sort((a, b) => a.id - b.id)
      if (this.entries.length > MAX) this.entries.splice(0, this.entries.length - MAX)
    },
    onMission(mission: Mission | null) {
      this.mission = mission
    },
    async loadHistory() {
      try {
        const data = await getTrace(300)
        for (const m of data.metrics) this._pushMetric(m)
        for (const e of data.entries) this.onTrace(e)
        if (data.mission) this.mission = data.mission
      } catch {
        /* 未配对或通道未就绪 */
      }
    }
  }
})
