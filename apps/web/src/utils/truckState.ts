export type TruckState = '' | 'none' | 'front' | 'back' | 'left' | 'right' | 'side' | 'estop'

export type ObstacleDir = 'front' | 'back' | 'left' | 'right' | 'side' | 'generic'

export const VALID_TRUCK_STATES = new Set<TruckState>(['none', 'front', 'back', 'left', 'right', 'side', 'estop'])

export const DIRECTIONAL_TRUCK_STATES = new Set<TruckState>(['front', 'back', 'left', 'right', 'side'])

export const OBSTACLE_META: Record<ObstacleDir, { label: string; guide: string }> = {
  front: { label: '前向避障', guide: '车头前方有障碍物，请清理车头通道' },
  back: { label: '后向避障', guide: '货叉后方有障碍物，请清理叉齿通道' },
  left: { label: '左侧避障', guide: '车身左侧有障碍物，请清理左侧通道' },
  right: { label: '右侧避障', guide: '车身右侧有障碍物，请清理右侧通道' },
  side: { label: '侧向避障', guide: '车身两侧有障碍物，请清理两侧通道' },
  generic: { label: '避障受阻', guide: '检测到周边障碍物，请清理车辆周围' }
}

export function resolveObstacleDir(alarm: string, truckState: TruckState): ObstacleDir | null {
  if (alarm !== 'stuck') return null
  if (DIRECTIONAL_TRUCK_STATES.has(truckState)) return truckState as ObstacleDir
  return 'generic'
}

export function stuckAlarmLabel(truckState: TruckState): string {
  if (DIRECTIONAL_TRUCK_STATES.has(truckState)) {
    return OBSTACLE_META[truckState as ObstacleDir].label
  }
  return OBSTACLE_META.generic.label
}
