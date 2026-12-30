# 话术表（zh-CN）

人设：冷静女声操作员；成功短句；失败略慢并带原因。

| 键 | 文本 | 场景 |
|----|------|------|
| wake_ack | 好的，我在 | 车载唤醒成功 |
| move_fwd | 好的，前进 | 运动 |
| move_back | 好的，后退 | 运动 |
| turn_left | 好的，左转 | 运动 |
| turn_right | 好的，右转 | 运动 |
| stop | 已停止 | 运动 |
| speed_up | 好的，加速 | 调速 |
| speed_down | 好的，减速 | 调速 |
| speed_set | 已调到{n} | 调速（trans 幅度 mm/s） |
| idle | 好的，空闲 | 任务 |
| dock | 好的，回充 | 任务（历史保留，语音已收口至 task_charge） |
| fork_extend_out | 好的，伸出货叉 | 货叉伸缩 |
| fork_extend_in | 好的，收回货叉 | 货叉伸缩 |
| fork_extend_to | 好的，货叉伸缩到{n}毫米 | 货叉伸缩 |
| confirm_fork_extend | 当前叉尺{current}毫米，确认{direction}到{n}毫米吗 | 货叉伸缩超阈值安全确认 |
| cancel_ok | 好的，已取消 | 交互（取消待确认/追问任务） |
| cancel_none | 当前没有待取消的操作 | 交互（无待取消操作时说「取消」） |
| task_reset | 好的，开始任务复位 | 任务（复位任务） |
| confirm_plan | 确认执行以下{count}步任务吗：{summary} | 多步语音复合指令整链确认（屏幕与追问日志明细） |
| confirm_plan_tts | 确认执行以下{count}步任务吗 | 多步语音复合指令整链确认语音播报（仅朗读步数，不展开各步详情） |
| plan_started | 好的，开始按顺序执行{count}步任务 | 多步语音内联任务流启动 |
| goto | 好的，前往{goal} | 任务 |
| query_battery | 电量百分之{n} | 问答 |
| query_charge_duration | 当前正在充电，已充电{duration}，电量百分之{n} | 问答（已充电时长，由 forkai-core 记录进入充电态时间戳） |
| query_charge_not_charging | 当前未在充电，电量百分之{n} | 问答（查询充电时长时当前未在充电） |
| query_mode | 当前模式{mode} | 问答 |
| query_pose | 位置 X{x} Y{y} | 问答 |
| query_fork | 叉高{n}毫米 | 问答 |
| query_fork_extend | 当前叉尺位置{n}毫米 | 问答（叉尺前移距离） |
| query_points | 当前地图共有{count}个点位：{points} | 问答（地图可用点位列表） |
| query_points_none | 当前地图没有可用点位 | 问答（地图无点位） |
| query_localization | 当前{mode}定位{status}，定位分{score} | 问答（定位模式、状态与定位分） |
| query_localization_noscore | 当前{mode}定位{status} | 问答（无定位分字段时兜底） |
| ack_failure_ok | 好的，已确认报错 | 交互（语音关闭任务失败弹窗） |
| ack_failure_none | 当前没有待确认的报错 | 交互（无待确认报错） |
| site_unlock_ok | 好的，已获取控制权 | 现场锁（车前本机语音免码获取控制权） |
| fail_site_unlock_remote | 仅支持在车前语音解锁，远程请用现场码解锁 | 现场锁（拒绝远程端通过语音绕过现场码） |
| site_lock_ok | 好的，已释放控制权 | 现场锁（语音释放控制权） |
| site_lock_none | 当前未持有控制权 | 现场锁（当前无人持有控制权） |
| fail_site_lock_not_holder | 当前控制权在其他终端，无法释放 | 现场锁（非持有者且非本机端无法释放） |
| query_motor | 电机{state} | 问答 |
| query_alarm | 告警状态{alarm} | 问答 |
| query_status | 电量百分之{n}，模式{mode}，{task}，告警{alarm} | 问答 |
| fail_unpaired | 失败：未配对 | 错误 |
| fail_no_site | 失败：未现场解锁 | 错误 |
| fail_lock | 失败：无点动控制权 | 错误 |
| fail_unknown | 失败：未识别指令 | 错误 |
| fail_asr | 失败：识别失败 | 错误 |
| fail_nlu | 没听清，请再说一次 | NLU/LLM 超时或非 JSON，整句不执行 |
| fail_ununderstood | 没听懂，请换个说法 | PTT 主动说话且非否定句时 LLM 返回空意图，避免静默误判为卡死 |
| fail_goto | 失败：站点无效 | 错误 |
| fail_point_not_found | 未找到点位 | 错误（地图 PathPoint 不存在） |
| fail_point_not_found_named | 未找到点位{point} | 错误（多步指令预检中指定点位不存在） |
| fail_point_pick_unconfigured | 点位{point}未配置取货参数，请先在地图点位中配置 | 错误（语音点位取货未配置点位工艺） |
| fail_point_place_unconfigured | 点位{point}未配置放货参数，请先在地图点位中配置 | 错误（语音点位放货未配置点位工艺） |
| fail_dock_not_found | 未找到充电桩 | 错误（地图 Dock 不存在） |
| fail_auto_localize_busy | 自动定位校准进行中，无法执行运动指令 | 错误（自动定位校准期间拦截运动/多步计划） |
| fail_manual_mode | 当前车辆处于手动模式，请先切换为自动模式 | 错误（车身处于手动模式，拦截任务/运动下发） |
| cal_wheel_zero | 即将开始舵轮零位标定，车辆将前后直线行驶，请注意安全避让 | 自动标定（动作前安全语音提醒） |
| cal_wheel_radius | 即将开始舵轮轮径标定，车辆将前后往返移动一米，请注意安全 | 自动标定（动作前安全语音提醒） |
| cal_wheel_base | 即将开始轴距标定，车辆将原地连续旋转五圈，请保持安全距离 | 自动标定（动作前安全语音提醒） |
| cal_wheel_base_high | 即将开始高位轴距标定，货叉将升起后原地旋转五圈，请注意安全 | 自动标定（动作前安全语音提醒） |
| cal_wheel_limit_left | 即将开始转向极限标定，车辆将原地逆时针旋转，请注意避让 | 自动标定（动作前安全语音提醒） |
| cal_wheel_limit_wait60 | 左转已完成，车辆进入六十秒回稳静置，请勿靠近 | 自动标定（60 秒回稳提示） |
| cal_wheel_limit_right | 静置即将结束，车辆将顺时针旋转，请注意周围安全 | 自动标定（顺时针旋转前提示） |
| cal_reset_loc | 即将原地旋转对准三面墙标定区，请注意安全 | 自动标定（动作前安全语音提醒） |
| cal_laser_yaw | 即将开始二维激光偏航角标定，车辆将直线前进，请注意前方安全 | 自动标定（动作前安全语音提醒） |
| cal_laser_x | 即将开始二维激光纵向外参标定，车辆将原地旋转，请注意避让 | 自动标定（动作前安全语音提醒） |
| cal_lidar3d_yaw | 即将开始三维主激光偏航角标定，车辆将往返直线行驶，请注意安全避让 | 自动标定（3D 激光偏航标定前提示） |
| cal_lidar3d_se2_straight | 即将开始三维主激光外参标定，车辆将先往返直线行驶，请注意安全 | 自动标定（3D SE(2) Stage 1 前提示） |
| cal_lidar3d_se2_rot | 直行采集完成，即将原地正反旋转，请注意避让 | 自动标定（3D SE(2) Stage 2 旋转前提示） |
| cal_fork | 即将开始货叉伸缩行程标定，货叉将连续前移和收回十次，请远离货叉区域 | 自动标定（货叉伸缩 cal_fork 前提示） |
| cal_done | 自动标定已全部完成，请核对参数变化结果 | 自动标定（完成播报） |
| cal_stopped | 标定已停止，车辆已静止 | 自动标定（人工停止播报） |
| cal_failed | 自动标定异常中断，请检查车辆状态 | 自动标定（异常中断播报） |
| fail_generic | 失败：{reason} | 错误 |

车载屏可以改任务和任务流相关话术。覆盖保存在 `services/core/data/console/utterance_overrides.json`，本表和 `utterances.zh-CN.json` 的默认文本不变。占位符必须与默认一致。
