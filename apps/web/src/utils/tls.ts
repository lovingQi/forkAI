import { createPairHandoff } from '@/api/console'
import { getPairToken } from '@/api/http'

export type ClientOs = 'ios' | 'android' | 'desktop'

export function detectClientOs(): ClientOs {
  const ua = navigator.userAgent || ''
  if (/iPad|iPhone|iPod/i.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)) {
    return 'ios'
  }
  if (/Android/i.test(ua)) return 'android'
  return 'desktop'
}

export function resolveHttpsOrigin(port: number): string {
  return `https://${window.location.hostname}:${port}`
}

export function buildHttpsTarget(origin: string, extraParams?: Record<string, string>): string {
  const current = new URL(window.location.href)
  const target = new URL(origin)
  target.pathname = current.pathname
  const sp = new URLSearchParams(current.search)
  if (extraParams) {
    for (const [k, v] of Object.entries(extraParams)) {
      if (v) sp.set(k, v)
    }
  }
  const search = sp.toString()
  target.search = search ? `?${search}` : ''
  target.hash = current.hash
  return target.toString()
}

export async function probeHttps(origin: string, timeoutMs = 1500): Promise<boolean> {
  const ac = new AbortController()
  const timer = window.setTimeout(() => ac.abort(), timeoutMs)
  try {
    const res = await fetch(`${origin.replace(/\/$/, '')}/api/health`, {
      method: 'GET',
      mode: 'cors',
      cache: 'no-store',
      signal: ac.signal
    })
    return res.ok
  } catch {
    return false
  } finally {
    window.clearTimeout(timer)
  }
}

/**
 * 从 HTTP 平滑切换到 HTTPS：若当前会话已配对，先向后端换取一次性 handoff 凭证，
 * 让目标 HTTPS 源通过 BootView 自动完成免重配接入并保留原 clientId/控制权。
 */
export async function navigateToHttpsWithHandoff(origin: string, replace = false): Promise<void> {
  let ticket = ''
  if (getPairToken()) {
    try {
      const res = await createPairHandoff()
      if (res?.ticket) ticket = res.ticket
    } catch {
      /* 未配对或网络异常时仍继续跳转到 HTTPS，由目标页回退配对流程 */
    }
  }
  const target = buildHttpsTarget(origin, ticket ? { join: ticket } : undefined)
  if (replace) {
    window.location.replace(target)
  } else {
    window.location.href = target
  }
}
