"""车端参数中文词典、白名单文件元数据、快捷卡片与业务分组定义。

单一事实来源：
- 为 jarvis-g `/api/params` 缺失中文名/说明/范围的真车参数补全元数据；
- 定义 `/usr/local/urobot/params` 下白名单文件与生效作用域（实时 / 重启 urobot.service）；
- 定义首页 6 大快捷卡片（避障安全、车体与货叉、激光与3D雷达、栈板识别、3D定位、速度限位）及对应字段绑定。
"""
from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# 1. jarvis-g 运行时段元数据与中文词典
# ---------------------------------------------------------------------------

RUNTIME_SECTION_META: dict[str, dict[str, Any]] = {
    "avoid": {"title": "避障安全", "group": "avoid", "effect": "immediate", "desc": "高低速避障内外圈、急停与超声波开关（保存后实时生效）"},
    "robot": {"title": "车体与运动基础", "group": "vehicle", "effect": "restart_urobot", "desc": "车体外形尺寸、轴距、最大线/角速度与加减速"},
    "laser": {"title": "主激光雷达 (laser)", "group": "laser", "effect": "restart_urobot", "desc": "jarvis-g 主激光安装位姿、扫描角度与量程"},
    "laser_back": {"title": "后激光雷达 (laser_back)", "group": "laser", "effect": "restart_urobot", "desc": "车尾 2D 激光安装位姿与量程"},
    "laser1": {"title": "左激光雷达 (laser1)", "group": "laser", "effect": "restart_urobot", "desc": "左侧 2D 激光安装位姿、屏蔽角与量程"},
    "laser2": {"title": "右激光雷达 (laser2)", "group": "laser", "effect": "restart_urobot", "desc": "右侧 2D 激光安装位姿、屏蔽角与量程"},
    "midback_left": {"title": "后左激光 (midback_left)", "group": "laser", "effect": "restart_urobot", "desc": "后左侧补盲 2D 激光"},
    "midback_right": {"title": "后右激光 (midback_right)", "group": "laser", "effect": "restart_urobot", "desc": "后右侧补盲 2D 激光"},
    "laser_left": {"title": "左激光雷达 (laser_left)", "group": "laser", "effect": "restart_urobot", "desc": "左侧激光配置（兼容别名）"},
    "laser_right": {"title": "右激光雷达 (laser_right)", "group": "laser", "effect": "restart_urobot", "desc": "右侧激光配置（兼容别名）"},
    "laser_top": {"title": "顶部激光雷达 (laser_top)", "group": "laser", "effect": "restart_urobot", "desc": "顶部激光配置"},
    "nav": {"title": "导航运行参数 (nav)", "group": "speed", "effect": "restart_urobot", "desc": "导航限速、到位容差与避障策略"},
    "loc": {"title": "2D 定位参数 (loc)", "group": "locator", "effect": "restart_urobot", "desc": "2D 粒子滤波定位与丢定位阈值"},
    "plan": {"title": "路径规划参数 (plan)", "group": "nav", "effect": "restart_urobot", "desc": "全局与局部规划分辨率及阻挡重规划"},
    "service": {"title": "系统服务端口 (service)", "group": "system", "effect": "restart_urobot", "desc": "UDP/故障延迟与任务通信端口"},
    "rms": {"title": "调度系统对接 (rms)", "group": "system", "effect": "restart_urobot", "desc": "RMS 调度同步、路径与故障上报开关"},
    "calibration": {"title": "运动标定 (calibration)", "group": "vehicle", "effect": "restart_urobot", "desc": "舵轮/前后零点及自动标定参数"},
    "tebconfig": {"title": "TEB 局部规划 (tebconfig)", "group": "nav", "effect": "restart_urobot", "desc": "TEB 控制器频率、障碍与优化权重"},
    "scene-loaded": {"title": "载货场景限速 (scene-loaded)", "group": "speed", "effect": "restart_urobot", "desc": "载货状态下的速度上限与激光屏蔽"},
}

_LASER_COMMON_FIELDS: dict[str, dict[str, Any]] = {
    "pos_x": {"name_zh": "安装 X 偏移", "desc_zh": "激光相对车体中心前后坐标", "unit": "mm", "ranges": [-3000, 3000]},
    "pos_y": {"name_zh": "安装 Y 偏移", "desc_zh": "激光相对车体中心左右坐标", "unit": "mm", "ranges": [-2000, 2000]},
    "pos_th": {"name_zh": "安装偏航角", "desc_zh": "激光安装朝向角度", "unit": "°", "ranges": [-180, 180]},
    "angle_min": {"name_zh": "起始扫描角", "desc_zh": "有效扫描起始角度", "unit": "°", "ranges": [-180, 180]},
    "angle_max": {"name_zh": "终止扫描角", "desc_zh": "有效扫描终止角度", "unit": "°", "ranges": [-180, 180]},
    "angle_increment": {"name_zh": "角度分辨率", "desc_zh": "相邻激光束夹角", "unit": "°", "ranges": [0.01, 5.0]},
    "angle_ignore": {"name_zh": "屏蔽角度区间", "desc_zh": "格式如 -180~-120,120~180", "unit": "°"},
    "range_min": {"name_zh": "最小测距", "desc_zh": "低于此距离的点云忽略", "unit": "m", "ranges": [0, 10]},
    "range_max": {"name_zh": "最大测距", "desc_zh": "超过此距离的点云忽略", "unit": "m", "ranges": [0.5, 100]},
    "flipped": {"name_zh": "镜像翻转", "desc_zh": "激光倒装时开启角度翻转"},
    "log": {"name_zh": "开启调试日志", "desc_zh": "记录该激光节点详细日志"},
    "log_level": {"name_zh": "日志级别", "desc_zh": "数值越大越精简", "ranges": [0, 6]},
}

RUNTIME_PARAM_META: dict[str, dict[str, dict[str, Any]]] = {
    "avoid": {
        "clearance_front_min": {"name_zh": "前方避障最小距离（内圈）", "desc_zh": "低速时前方停障边界", "unit": "mm", "ranges": [0, 5000]},
        "clearance_front_max": {"name_zh": "前方避障最大距离（外圈）", "desc_zh": "高速时前方停障边界", "unit": "mm", "ranges": [0, 6000]},
        "clearance_back_min": {"name_zh": "后方避障最小距离（内圈）", "desc_zh": "低速时后方停障边界", "unit": "mm", "ranges": [0, 5000]},
        "clearance_back_max": {"name_zh": "后方避障最大距离（外圈）", "desc_zh": "高速时后方停障边界", "unit": "mm", "ranges": [0, 6000]},
        "clearance_side_min": {"name_zh": "侧向避障最小距离（内圈）", "desc_zh": "低速时两侧停障边界", "unit": "mm", "ranges": [0, 3000]},
        "clearance_side_max": {"name_zh": "侧向避障最大距离（外圈）", "desc_zh": "高速时两侧停障边界", "unit": "mm", "ranges": [0, 3000]},
        "clearance_slow_vel": {"name_zh": "避障内圈速度阈值", "desc_zh": "低于此速度采用内圈避障框", "unit": "mm/s", "ranges": [0, 2000]},
        "clearance_fast_vel": {"name_zh": "避障外圈速度阈值", "desc_zh": "高于此速度采用外圈避障框", "unit": "mm/s", "ranges": [0, 3000]},
        "enable_shrink": {"name_zh": "启用速度自适应缩框", "desc_zh": "按当前车速在内外圈间插值缩放避障区"},
        "enable_sonar": {"name_zh": "启用超声波避障", "desc_zh": "总开关"},
        "enable_sonar_front": {"name_zh": "启用前超声波", "desc_zh": "前向超声波参与停障"},
        "enable_sonar_back": {"name_zh": "启用后超声波", "desc_zh": "后向超声波参与停障"},
        "use_estop": {"name_zh": "障碍物触发急停", "desc_zh": "近距触发急停保护"},
        "use_forbidden": {"name_zh": "启用地图禁行区", "desc_zh": "避障结合地图禁行区生效"},
        "estop_min_vel_empty": {"name_zh": "空载急停判定速度", "desc_zh": "空载下触发急停的速度阈值", "unit": "mm/s", "ranges": [0, 3000]},
        "estop_min_vel_full": {"name_zh": "满载急停判定速度", "desc_zh": "满载下触发急停的速度阈值", "unit": "mm/s", "ranges": [0, 3000]},
        "ignore_from_when_forward": {"name_zh": "前进忽略后方起算点", "desc_zh": "前进时忽略该坐标后方障碍", "unit": "mm", "ranges": [-3000, 3000]},
        "ignore_from_when_backward": {"name_zh": "后退忽略前方起算点", "desc_zh": "后退时忽略该坐标前方障碍", "unit": "mm", "ranges": [-3000, 3000]},
        "log": {"name_zh": "开启避障调试日志", "desc_zh": "记录避障检测详细日志"},
    },
    "robot": {
        "size_width": {"name_zh": "车体宽度", "desc_zh": "车辆包络总宽", "unit": "mm", "ranges": [400, 3000]},
        "size_length": {"name_zh": "车体总长", "desc_zh": "前段长度 + 后段长度", "unit": "mm", "ranges": [500, 5000]},
        "size_length_front": {"name_zh": "车体前段长度", "desc_zh": "旋转中心到车体最前端距离", "unit": "mm", "ranges": [100, 4000]},
        "size_length_rear": {"name_zh": "车体后段长度", "desc_zh": "旋转中心到车体最后端距离", "unit": "mm", "ranges": [100, 3000]},
        "size_radius": {"name_zh": "车体旋转外接半径", "desc_zh": "原地转向包络半径", "unit": "mm", "ranges": [300, 4000]},
        "size_zhoujk": {"name_zh": "空载轴距", "desc_zh": "空载有效轴距", "unit": "mm", "ranges": [200, 3500]},
        "size_zhoujm": {"name_zh": "满载轴距", "desc_zh": "满载有效轴距", "unit": "mm", "ranges": [200, 3500]},
        "Max_ForkDis": {"name_zh": "货叉最大前移距离", "desc_zh": "前移机构最大行程", "unit": "mm", "ranges": [0, 2000]},
        "Zero_encoder": {"name_zh": "舵轮零位编码器值", "desc_zh": "舵轮回正基准编码器计数"},
        "speed_trans_max": {"name_zh": "最大直线速度", "desc_zh": "底盘允许的最高直线车速", "unit": "mm/s", "ranges": [100, 3000]},
        "speed_trans_acc": {"name_zh": "直线加速度", "desc_zh": "起步加速上限", "unit": "mm/s²", "ranges": [50, 3000]},
        "speed_trans_dec": {"name_zh": "直线减速度", "desc_zh": "常规减速上限", "unit": "mm/s²", "ranges": [50, 3000]},
        "speed_rotate_max": {"name_zh": "最大角速度", "desc_zh": "底盘允许的最高转向角速度", "unit": "°/s", "ranges": [5, 180]},
        "speed_rotate_acc": {"name_zh": "角加速度", "desc_zh": "转向加速上限", "unit": "°/s²", "ranges": [10, 360]},
        "speed_rotate_dec": {"name_zh": "角减速度", "desc_zh": "转向减速上限", "unit": "°/s²", "ranges": [10, 360]},
        "rotate_ratio": {"name_zh": "转向比例系数", "desc_zh": "转向控制增益百分比", "unit": "%", "ranges": [10, 200]},
        "loop_time": {"name_zh": "控制周期", "desc_zh": "底盘控制循环周期", "unit": "ms", "ranges": [10, 1000]},
        "time_gap_max": {"name_zh": "通信超时阈值", "desc_zh": "控制指令最大允许间隔", "unit": "ms", "ranges": [100, 5000]},
        "is_circle": {"name_zh": "圆形车体轮廓", "desc_zh": "叉车为矩形车体，通常关闭"},
        "baudrate": {"name_zh": "底盘串口波特率", "desc_zh": "串口模式通信速率"},
        "log": {"name_zh": "开启底盘日志", "desc_zh": "记录底盘通信与状态日志"},
        "log_level": {"name_zh": "底盘日志级别", "desc_zh": "数值越大越精简", "ranges": [0, 6]},
    },
    "laser": _LASER_COMMON_FIELDS,
    "laser_back": _LASER_COMMON_FIELDS,
    "laser1": _LASER_COMMON_FIELDS,
    "laser2": _LASER_COMMON_FIELDS,
    "midback_left": _LASER_COMMON_FIELDS,
    "midback_right": _LASER_COMMON_FIELDS,
    "laser_left": _LASER_COMMON_FIELDS,
    "laser_right": _LASER_COMMON_FIELDS,
    "laser_top": _LASER_COMMON_FIELDS,
    "nav": {
        "limit_run_linear_max_vel": {"name_zh": "运行最大线速度", "desc_zh": "导航常规行驶最高线速度", "unit": "mm/s", "ranges": [100, 3000]},
        "limit_run_linear_acceleration": {"name_zh": "运行线加速度", "desc_zh": "导航行驶加速度", "unit": "mm/s²", "ranges": [50, 3000]},
        "limit_run_linear_deceleration": {"name_zh": "运行线减速度", "desc_zh": "导航行驶减速度", "unit": "mm/s²", "ranges": [50, 3000]},
        "limit_run_rotate_max_vel": {"name_zh": "运行最大角速度", "desc_zh": "导航行驶最高转向速度", "unit": "°/s", "ranges": [5, 180]},
        "limit_goal_linear_max_vel": {"name_zh": "近目标最大线速度", "desc_zh": "接近目标点时的限速", "unit": "mm/s", "ranges": [50, 2000]},
        "limit_goal_rotate_max_vel": {"name_zh": "近目标最大角速度", "desc_zh": "接近目标点时的转向限速", "unit": "°/s", "ranges": [5, 120]},
        "goal_distance_tolerance": {"name_zh": "到位距离容差", "desc_zh": "判定到达目标点的距离误差", "unit": "mm", "ranges": [5, 500]},
        "goal_angle_tolerance": {"name_zh": "到位角度容差", "desc_zh": "判定到达目标点的角度误差", "unit": "°", "ranges": [0.5, 30]},
        "goal_occupied_stop_distance": {"name_zh": "目标被占停障距离", "desc_zh": "目标点有障碍时的停靠距离", "unit": "mm", "ranges": [50, 3000]},
        "dwa_avoidance": {"name_zh": "启用 DWA 避障", "desc_zh": "局部动态窗口避障"},
    },
}

# ---------------------------------------------------------------------------
# 2. 车端文件级配置白名单与目录分类
# ---------------------------------------------------------------------------

# 屏蔽的顶层目录与文件名模式（地图/二进制/临时备份不走参数管理）
BLOCKED_TOP_DIRS = {"map", "612"}
ALLOWED_TEXT_EXTS = {".json", ".yaml", ".yml", ".conf", ".md"}
MAX_FILE_BYTES = 2 * 1024 * 1024  # 2MB

# 白名单文件元数据（相对 /usr/local/urobot/params）
WHITELIST_FILES: dict[str, dict[str, Any]] = {
    # --- ROS bringup (jarvis/) ---
    "jarvis/robot.json": {
        "label": "ROS 整车总配置 (robot.json)",
        "desc": "底盘接口、TF、2D/3D 定位器开关、诊断、录制与 Foxglove 总入口",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": True,
    },
    "jarvis/site-nodes.json": {
        "label": "站点附加节点 (site-nodes.json)",
        "desc": "前深度相机驱动 (berxel_camera) 与电机日志节点",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": True,
    },
    "jarvis/sensors/lasers.json": {
        "label": "2D 激光驱动与外参 (lasers.json)",
        "desc": "前/后/左/右/后左/后右 2D 激光 IP、扫描角、外参及滤波器",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/sensors/lidars.json": {
        "label": "3D 激光雷达配置 (lidars.json)",
        "desc": "Livox Mid360 IP、外参、IMU 与 3D 障碍物高度/坡度滤波",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/sensors/cameras.json": {
        "label": "2D 相机配置 (cameras.json)",
        "desc": "各方位普通相机开关与参数",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/sensors/depth_cameras.json": {
        "label": "深度相机配置 (depth_cameras.json)",
        "desc": "各方位深度相机开关与外参",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/sensors/imus.json": {
        "label": "IMU 传感器配置 (imus.json)",
        "desc": "车载 IMU 参数",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/sensors/code_readers.json": {
        "label": "扫码相机配置 (code_readers.json)",
        "desc": "二维码/条码读码器参数",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/sensors/p150e_capture.json": {
        "label": "P150E 深度采集参数 (p150e_capture.json)",
        "desc": "前深度相机分辨率、帧率与对齐设置",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/locator/locator3d.json": {
        "label": "3D 定位参数 (locator3d.json)",
        "desc": "Mid360/Helios 点云范围、体素、NDT 匹配、定位收敛与功能开关",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/locator/locator2d.json": {
        "label": "2D 定位参数 (locator2d.json)",
        "desc": "2D 激光定位与反光柱参数",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/locator/odom_fusion.json": {
        "label": "里程计融合 (odom_fusion.json)",
        "desc": "里程计融合频率、超时与运动模型",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/mapping/mapping_profile.json": {
        "label": "3D 建图配置 (mapping_profile.json)",
        "desc": "建图管线输入、输出与算法参数",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/diagnostics/diagnostics.json": {
        "label": "诊断监控配置 (diagnostics.json)",
        "desc": "系统/底盘/传感器/定位诊断规则",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/diagnostics/error_codes.json": {
        "label": "故障码表 (error_codes.json)",
        "desc": "ROS 侧 FATAL/ERROR/WARNING/NOTICE 定义",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/recorder/recorder.json": {
        "label": "数据录制配置 (recorder.json)",
        "desc": "故障自动录包与录制限额",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/pose_estimator/pose_estimator.json": {
        "label": "位姿估计器 (pose_estimator.json)",
        "desc": "视觉/目标位姿估计配置",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "jarvis/assets/load_compensation/extrinsics.json": {
        "label": "载货外参补偿 (extrinsics.json)",
        "desc": "载货沉降时的激光外参补偿",
        "category": "ros",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    # --- 核心业务与设备 (params/) ---
    "service/flttask.json": {
        "label": "叉车业务与栈板参数 (flttask.json)",
        "desc": "通用安全高度、循迹限速、栈板识别参数、货叉区域与绕障策略",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "service/fltobs.json": {
        "label": "叉车避障与绕障 (fltobs.json)",
        "desc": "绕障开关、安全边距、退避距离与点云聚类阈值",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "device/robot_adapter.json": {
        "label": "车型货叉限位与 MPC (robot_adapter.json)",
        "desc": "各车型（R1500/A1500/P1500/P2000）货叉最低/最高限位及 MPC 权重",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": True,
    },
    "device/robot_jarvis_flt.json": {
        "label": "车体基础文件 (robot_jarvis_flt.json)",
        "desc": "对应 /api/params 的 robot 段磁盘源文件",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "device/laser_jarvis.json": {
        "label": "主激光文件 (laser_jarvis.json)",
        "desc": "对应 jarvis-g 主激光配置",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "device/laser_back.json": {
        "label": "后激光文件 (laser_back.json)",
        "desc": "对应 jarvis-g 后激光配置",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "device/laser_left.json": {
        "label": "左激光文件 (laser_left.json)",
        "desc": "对应 jarvis-g 左激光 (laser1) 配置",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "device/laser_right.json": {
        "label": "右激光文件 (laser_right.json)",
        "desc": "对应 jarvis-g 右激光 (laser2) 配置",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "device/back_left.json": {
        "label": "后左激光文件 (back_left.json)",
        "desc": "对应 jarvis-g 后左激光 (midback_left) 配置",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "device/back_right.json": {
        "label": "后右激光文件 (back_right.json)",
        "desc": "对应 jarvis-g 后右激光 (midback_right) 配置",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "algo/nav.json": {
        "label": "导航算法参数 (nav.json)",
        "desc": "运行/近目标速度与加减速、到位容差、避障开关",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "algo/loc.json": {
        "label": "2D 定位算法 (loc.json)",
        "desc": "粒子滤波定位与丢失判定参数",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "algo/plan.json": {
        "label": "路径规划算法 (plan.json)",
        "desc": "全局/局部规划分辨率与重规划距离",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "service/service.json": {
        "label": "服务通信配置 (service.json)",
        "desc": "UDP 端口与故障延迟",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "service/info.json": {
        "label": "充电/IO/语音基础配置 (info.json)",
        "desc": "自动回充百分比、IO 开关与音量",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "service/rms.json": {
        "label": "调度对接配置 (rms.json)",
        "desc": "RMS 任务/状态/故障上报开关",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "service/tebconfig.json": {
        "label": "TEB 局部规划 (tebconfig.json)",
        "desc": "TEB 控制器与障碍物优化参数",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
    "service/calibration.json": {
        "label": "标定配置 (calibration.json)",
        "desc": "前后及舵轮极限标定参数",
        "category": "business",
        "restartScope": "restart_urobot",
        "highRisk": False,
    },
}

# 旧布局残留子目录标记（用于前端目录树提示用户“非当前主入口引用”）
LEGACY_JARVIS_SUBDIRS = {"localization", "operations", "perception", "platform"}

# ---------------------------------------------------------------------------
# 3. 首页 6 大快捷卡片 & 现场实施/运维业务分组字段定义
# ---------------------------------------------------------------------------

def build_quick_card_specs(robot_sub_type: str = "R1500") -> list[dict[str, Any]]:
    """构造 6 大常用快捷卡片及其结构化字段绑定。"""
    sub = (robot_sub_type or "R1500").strip() or "R1500"
    return [
        {
            "id": "avoid",
            "title": "避障安全",
            "subtitle": "高低速保护框、急停与绕障策略",
            "icon": "shield",
            "previewFocus": {"section": "avoid", "key": ""},
            "summaryKeys": [
                {"source": "runtime", "section": "avoid", "key": "clearance_front_max", "label": "前外圈", "unit": "mm"},
                {"source": "runtime", "section": "avoid", "key": "clearance_side_max", "label": "侧外圈", "unit": "mm"},
                {"source": "file", "file": "service/fltobs.json", "path": "enable_avoid", "label": "动态绕障"},
            ],
            "groups": [
                {
                    "id": "avoid_runtime",
                    "title": "避障保护框（实时生效）",
                    "source": "runtime",
                    "section": "avoid",
                    "effect": "immediate",
                    "fields": [
                        {"key": "clearance_front_min"},
                        {"key": "clearance_front_max"},
                        {"key": "clearance_back_min"},
                        {"key": "clearance_back_max"},
                        {"key": "clearance_side_min"},
                        {"key": "clearance_side_max"},
                        {"key": "clearance_slow_vel"},
                        {"key": "clearance_fast_vel"},
                        {"key": "enable_shrink"},
                        {"key": "use_estop"},
                        {"key": "use_forbidden"},
                        {"key": "enable_sonar"},
                        {"key": "enable_sonar_front"},
                        {"key": "enable_sonar_back"},
                        {"key": "estop_min_vel_empty"},
                        {"key": "estop_min_vel_full"},
                    ],
                },
                {
                    "id": "avoid_fltobs",
                    "title": "绕障检测参数（service/fltobs.json）",
                    "source": "file",
                    "file": "service/fltobs.json",
                    "effect": "restart_urobot",
                    "fields": [
                        {"path": "enable_avoid", "name_zh": "启用动态绕障", "desc_zh": "遇到静态障碍尝试局部绕行", "type": "bool"},
                        {"path": "safe_dis", "name_zh": "绕障安全距离", "desc_zh": "绕行路径与障碍最小间距", "unit": "m", "type": "double", "ranges": [0.1, 3.0]},
                        {"path": "detour_max_speed", "name_zh": "绕障最大速度", "desc_zh": "绕障时的限速上限", "unit": "mm/s", "type": "int", "ranges": [100, 1500]},
                        {"path": "detour_retreat_dist", "name_zh": "遇阻后退距离", "desc_zh": "无法绕过时的退避距离", "unit": "mm", "type": "int", "ranges": [0, 3000]},
                        {"path": "detour_retreat_speed", "name_zh": "遇阻后退速度", "desc_zh": "退避动作车速", "unit": "mm/s", "type": "int", "ranges": [100, 1000]},
                        {"path": "detour_boundary_margin", "name_zh": "通道边界余量", "desc_zh": "距离可行通道边缘的安全余量", "unit": "m", "type": "double", "ranges": [0.05, 2.0]},
                        {"path": "obs_height", "name_zh": "障碍物最低高度", "desc_zh": "低于该高度的地面噪点忽略", "unit": "m", "type": "double", "ranges": [0.02, 2.0]},
                        {"path": "front_adjust", "name_zh": "前向膨胀余量", "desc_zh": "局部代价地图车头膨胀", "unit": "m", "type": "double", "ranges": [0.0, 2.0]},
                        {"path": "rear_adjust", "name_zh": "后向膨胀余量", "desc_zh": "局部代价地图车尾膨胀", "unit": "m", "type": "double", "ranges": [0.0, 2.0]},
                        {"path": "width_adjust", "name_zh": "侧向膨胀余量", "desc_zh": "局部代价地图车宽膨胀", "unit": "m", "type": "double", "ranges": [0.0, 2.0]},
                    ],
                },
            ],
        },
        {
            "id": "vehicle",
            "title": "车体与货叉",
            "subtitle": f"车体包络尺寸、{sub} 货叉限位与通用高度",
            "icon": "truck",
            "previewFocus": {"section": "robot", "key": "size_width"},
            "summaryKeys": [
                {"source": "runtime", "section": "robot", "key": "size_width", "label": "车宽", "unit": "mm"},
                {"source": "runtime", "section": "robot", "key": "size_length", "label": "车长", "unit": "mm"},
                {"source": "file", "file": "device/robot_adapter.json", "path": f"{sub}.fork_lift.forklift_maxpos", "label": "货叉上限", "unit": "mm"},
            ],
            "groups": [
                {
                    "id": "vehicle_size",
                    "title": "车体尺寸与行程（robot）",
                    "source": "runtime",
                    "section": "robot",
                    "effect": "restart_urobot",
                    "fields": [
                        {"key": "size_width"},
                        {"key": "size_length"},
                        {"key": "size_length_front"},
                        {"key": "size_length_rear"},
                        {"key": "size_radius"},
                        {"key": "size_zhoujk"},
                        {"key": "size_zhoujm"},
                        {"key": "Max_ForkDis"},
                        {"key": "Zero_encoder"},
                    ],
                },
                {
                    "id": "vehicle_adapter",
                    "title": f"车型货叉限位（device/robot_adapter.json · {sub}）",
                    "source": "file",
                    "file": "device/robot_adapter.json",
                    "effect": "restart_urobot",
                    "fields": [
                        {"path": f"{sub}.fork_lift.forklift_minpos", "name_zh": f"{sub} 货叉最低限位", "desc_zh": "货叉下降软件下限", "unit": "mm", "type": "int", "ranges": [0, 500]},
                        {"path": f"{sub}.fork_lift.forklift_maxpos", "name_zh": f"{sub} 货叉最高限位", "desc_zh": "货叉举升软件上限", "unit": "mm", "type": "int", "ranges": [100, 6000]},
                    ],
                },
                {
                    "id": "vehicle_common",
                    "title": "货叉通用作业高度（service/flttask.json · common）",
                    "source": "file",
                    "file": "service/flttask.json",
                    "effect": "restart_urobot",
                    "fields": [
                        {"path": "common.PalletHeight", "name_zh": "默认栈板高度", "desc_zh": "标准栈板高度参考", "unit": "mm", "type": "int", "ranges": [50, 500]},
                        {"path": "common.loadheight", "name_zh": "载货行驶推荐高度", "desc_zh": "叉货后行进离地高度", "unit": "mm", "type": "int", "ranges": [50, 1000]},
                        {"path": "common.HeightBackLaserOpen", "name_zh": "开启后激光举升高度", "desc_zh": "货叉高于此高度时开启尾部激光", "unit": "mm", "type": "int", "ranges": [0, 2000]},
                        {"path": "common.loc_score_tolerance", "name_zh": "定位得分容差", "desc_zh": "定位质量下限阈值", "type": "int", "ranges": [50, 1000]},
                        {"path": "common.warnpowercet", "name_zh": "低电量告警阈值", "desc_zh": "触发低电提醒的电量百分比", "unit": "%", "type": "int", "ranges": [5, 50]},
                        {"path": "common.slow_stop_ms", "name_zh": "缓停持续时间", "desc_zh": "异常缓停降速窗口", "unit": "ms", "type": "int", "ranges": [100, 10000]},
                        {"path": "common.laser_out_of_date_slow_stop_enable", "name_zh": "激光超时缓停", "desc_zh": "激光数据断流时触发缓停", "type": "bool"},
                        {"path": "common.loc_low_score_slow_stop_enable", "name_zh": "低定位得分缓停", "desc_zh": "定位得分过低时触发缓停", "type": "bool"},
                    ],
                },
            ],
        },
        {
            "id": "laser",
            "title": "激光与 3D 雷达",
            "subtitle": "2D 激光外参/滤波与 Mid360 3D 障碍过滤",
            "icon": "radar",
            "previewFocus": {"section": "laser", "key": ""},
            "summaryKeys": [
                {"source": "file", "file": "jarvis/sensors/lidars.json", "path": "front.delta_yaw_deg", "label": "Mid360偏航微调", "unit": "°"},
                {"source": "file", "file": "jarvis/sensors/lidars.json", "path": "obstacle.scan_max_height", "label": "3D障碍上限", "unit": "m"},
                {"source": "file", "file": "jarvis/sensors/lasers.json", "path": "left.enable", "label": "左2D激光"},
            ],
            "groups": [
                {
                    "id": "ros_lidar_front",
                    "title": "3D 激光雷达外参与障碍滤波（jarvis/sensors/lidars.json）",
                    "source": "file",
                    "file": "jarvis/sensors/lidars.json",
                    "effect": "restart_urobot",
                    "fields": [
                        {"path": "front.enable", "name_zh": "启用主 3D 雷达", "desc_zh": "顶部 Livox Mid360 开关", "type": "bool"},
                        {"path": "front.ip", "name_zh": "3D 雷达 IP", "desc_zh": "Mid360 设备 IP 地址", "type": "string"},
                        {"path": "front.obstacle_enable", "name_zh": "3D 点云参与避障", "desc_zh": "将 3D 点云投影为 2D 避障扫描", "type": "bool"},
                        {"path": "front.x_m", "name_zh": "3D 雷达安装 X", "desc_zh": "相对 base_link 前向偏移", "unit": "m", "type": "double", "ranges": [-3.0, 3.0]},
                        {"path": "front.y_m", "name_zh": "3D 雷达安装 Y", "desc_zh": "相对 base_link 左向偏移", "unit": "m", "type": "double", "ranges": [-2.0, 2.0]},
                        {"path": "front.z_m", "name_zh": "3D 雷达安装 Z", "desc_zh": "相对地面高度", "unit": "m", "type": "double", "ranges": [0.0, 4.0]},
                        {"path": "front.delta_yaw_deg", "name_zh": "3D 雷达偏航标定微调", "desc_zh": "现场外参微调偏航角", "unit": "°", "type": "double", "ranges": [-30.0, 30.0]},
                        {"path": "obstacle.scan_use_height_filter", "name_zh": "启用 3D 障碍高度过滤", "desc_zh": "仅保留高低阈值之间的障碍点", "type": "bool"},
                        {"path": "obstacle.scan_min_height", "name_zh": "3D 障碍最低高度", "desc_zh": "过滤地面反射点", "unit": "m", "type": "double", "ranges": [-0.5, 1.5]},
                        {"path": "obstacle.scan_max_height", "name_zh": "3D 障碍最高高度", "desc_zh": "过滤车顶以上吊顶/管线", "unit": "m", "type": "double", "ranges": [0.5, 5.0]},
                        {"path": "obstacle.scan_range_max", "name_zh": "3D 障碍最大检测距离", "desc_zh": "避障扫描有效半径", "unit": "m", "type": "double", "ranges": [1.0, 60.0]},
                        {"path": "obstacle.ground_global_slope_max_angle_deg", "name_zh": "地面全局坡度上限", "desc_zh": "地面分割允许的最大坡度", "unit": "°", "type": "double", "ranges": [1.0, 35.0]},
                    ],
                },
                {
                    "id": "ros_lasers_2d",
                    "title": "ROS 2D 激光驱动与外参（jarvis/sensors/lasers.json）",
                    "source": "file",
                    "file": "jarvis/sensors/lasers.json",
                    "effect": "restart_urobot",
                    "fields": [
                        {"path": "left.enable", "name_zh": "启用左激光", "desc_zh": "左侧 2D 避障激光", "type": "bool"},
                        {"path": "left.connection_hostname", "name_zh": "左激光 IP", "desc_zh": "左激光网络地址", "type": "string"},
                        {"path": "left.scan_start_angle", "name_zh": "左激光起始角", "unit": "°", "type": "double", "ranges": [-180, 180]},
                        {"path": "left.scan_end_angle", "name_zh": "左激光终止角", "unit": "°", "type": "double", "ranges": [-180, 180]},
                        {"path": "left.delta_yaw_deg", "name_zh": "左激光偏航微调", "unit": "°", "type": "double", "ranges": [-20, 20]},
                        {"path": "right.enable", "name_zh": "启用右激光", "desc_zh": "右侧 2D 避障激光", "type": "bool"},
                        {"path": "right.connection_hostname", "name_zh": "右激光 IP", "desc_zh": "右激光网络地址", "type": "string"},
                        {"path": "right.scan_start_angle", "name_zh": "右激光起始角", "unit": "°", "type": "double", "ranges": [-180, 180]},
                        {"path": "right.scan_end_angle", "name_zh": "右激光终止角", "unit": "°", "type": "double", "ranges": [-180, 180]},
                        {"path": "right.delta_yaw_deg", "name_zh": "右激光偏航微调", "unit": "°", "type": "double", "ranges": [-20, 20]},
                        {"path": "back.enable", "name_zh": "启用后激光", "desc_zh": "车尾 2D 激光", "type": "bool"},
                        {"path": "back.connection_hostname", "name_zh": "后激光 IP", "desc_zh": "后激光网络地址", "type": "string"},
                        {"path": "back.scan_start_angle", "name_zh": "后激光起始角", "unit": "°", "type": "double", "ranges": [-180, 180]},
                        {"path": "back.scan_end_angle", "name_zh": "后激光终止角", "unit": "°", "type": "double", "ranges": [-180, 180]},
                        {"path": "back.delta_yaw_deg", "name_zh": "后激光偏航微调", "unit": "°", "type": "double", "ranges": [-20, 20]},
                        {"path": "back_left.enable", "name_zh": "启用后左激光", "desc_zh": "后左侧补盲激光", "type": "bool"},
                        {"path": "back_right.enable", "name_zh": "启用后右激光", "desc_zh": "后右侧补盲激光", "type": "bool"},
                    ],
                },
            ],
        },
        {
            "id": "pallet",
            "title": "栈板识别",
            "subtitle": "栈板视觉识别距离、偏置与货叉区域",
            "icon": "box",
            "previewFocus": {"section": "robot", "key": ""},
            "summaryKeys": [
                {"source": "file", "file": "service/flttask.json", "path": "get_pallet.extra_dis", "label": "插取额外深度", "unit": "mm"},
                {"source": "file", "file": "service/flttask.json", "path": "get_pallet.pallet_width", "label": "栈板宽度", "unit": "mm"},
                {"source": "file", "file": "service/flttask.json", "path": "get_pallet.single_baffle_mode", "label": "单挡板模式"},
            ],
            "groups": [
                {
                    "id": "pallet_get",
                    "title": "栈板识别与插取（service/flttask.json · get_pallet）",
                    "source": "file",
                    "file": "service/flttask.json",
                    "effect": "restart_urobot",
                    "fields": [
                        {"path": "get_pallet.camstartdis", "name_zh": "开启相机识别距离", "desc_zh": "距离栈板点多远开始识别", "unit": "mm", "type": "int", "ranges": [500, 6000]},
                        {"path": "get_pallet.judge_dis", "name_zh": "栈板有效判定距离", "desc_zh": "识别结果采信距离上限", "unit": "mm", "type": "int", "ranges": [500, 5000]},
                        {"path": "get_pallet.camtorobot", "name_zh": "相机到车体纵向偏移", "desc_zh": "相机坐标系与车体基准差值", "unit": "mm", "type": "int", "ranges": [-1000, 1000]},
                        {"path": "get_pallet.extra_dis", "name_zh": "插取额外伸入距离", "desc_zh": "货叉插进栈板的附加深度", "unit": "mm", "type": "int", "ranges": [0, 1000]},
                        {"path": "get_pallet.fixed_dis", "name_zh": "固定补偿距离", "desc_zh": "插取末端固定微调", "unit": "mm", "type": "int", "ranges": [-200, 500]},
                        {"path": "get_pallet.push_dis", "name_zh": "末端轻推距离", "desc_zh": "贴合栈板的补偿距离", "unit": "mm", "type": "int", "ranges": [0, 200]},
                        {"path": "get_pallet.heading_offset", "name_zh": "允许最大偏航角", "desc_zh": "栈板倾斜角度容忍上限", "unit": "°", "type": "double", "ranges": [0, 45]},
                        {"path": "get_pallet.lateral_offset", "name_zh": "允许最大横向偏移", "desc_zh": "栈板左右偏移容忍上限", "unit": "mm", "type": "int", "ranges": [0, 500]},
                        {"path": "get_pallet.max_x_dis_offset", "name_zh": "允许最大纵向偏差", "desc_zh": "栈板前后位置偏移上限", "unit": "mm", "type": "int", "ranges": [0, 1500]},
                        {"path": "get_pallet.pallet_width", "name_zh": "标准栈板宽度", "desc_zh": "识别匹配的目标栈板宽度", "unit": "mm", "type": "int", "ranges": [400, 2500]},
                        {"path": "get_pallet.pallet_height", "name_zh": "标准栈板高度", "desc_zh": "识别匹配的目标栈板高度", "unit": "mm", "type": "int", "ranges": [50, 500]},
                        {"path": "get_pallet.camminlv", "name_zh": "识别段最低线速度", "desc_zh": "视觉对准阶段最低车速", "unit": "mm/s", "type": "int", "ranges": [10, 500]},
                        {"path": "get_pallet.camctrmode", "name_zh": "相机控制模式", "desc_zh": "0=默认模式", "type": "int", "ranges": [0, 10]},
                        {"path": "get_pallet.single_baffle_mode", "name_zh": "单挡板/川字栈板模式", "desc_zh": "适配单侧挡板检测逻辑", "type": "bool"},
                    ],
                },
                {
                    "id": "pallet_fork_area",
                    "title": "货叉进出栈板区域（service/flttask.json · fork_area）",
                    "source": "file",
                    "file": "service/flttask.json",
                    "effect": "restart_urobot",
                    "fields": [
                        {"path": "fork_area.shortdis", "name_zh": "短距屏蔽切换距离", "desc_zh": "接近栈板后切入短距区域阈值", "unit": "mm", "type": "int", "ranges": [100, 3000]},
                        {"path": "fork_area.disable_io_in_iosheild", "name_zh": "IO 屏蔽区禁用触发", "desc_zh": "进入 IO 屏蔽区时忽略光电触发", "type": "bool"},
                        {"path": "fork_area.disable_io_in_outpallet", "name_zh": "出栈板阶段禁用 IO", "desc_zh": "退出栈板过程中忽略光电触发", "type": "bool"},
                    ],
                },
            ],
        },
        {
            "id": "locator3d",
            "title": "3D 定位",
            "subtitle": "定位器启用、Mid360 点云预处理与 NDT 匹配",
            "icon": "compass",
            "previewFocus": None,
            "summaryKeys": [
                {"source": "file", "file": "jarvis/robot.json", "path": "locator.locator3d_enable", "label": "3D定位"},
                {"source": "file", "file": "jarvis/locator/locator3d.json", "path": "ndt.fine_resolution_m", "label": "NDT精细", "unit": "m"},
                {"source": "file", "file": "jarvis/locator/locator3d.json", "path": "localization.maximum_translation_correction_m", "label": "最大修正", "unit": "m"},
            ],
            "groups": [
                {
                    "id": "locator_switch",
                    "title": "定位器启停与延迟（jarvis/robot.json · locator）",
                    "source": "file",
                    "file": "jarvis/robot.json",
                    "effect": "restart_urobot",
                    "fields": [
                        {"path": "locator.locator3d_enable", "name_zh": "启用 3D 激光定位", "desc_zh": "开机拉起 traverse_localization", "type": "bool"},
                        {"path": "locator.locator2d_enable", "name_zh": "启用 2D 激光定位", "desc_zh": "与 3D 定位通常互斥", "type": "bool"},
                        {"path": "locator.odom_fusion_enable", "name_zh": "启用里程计融合", "desc_zh": "融合底盘编码器与 IMU", "type": "bool"},
                        {"path": "locator.locator3d_start_delay_sec", "name_zh": "3D 定位启动延时", "desc_zh": "等待雷达与底盘就绪的延时", "unit": "s", "type": "int", "ranges": [0, 120]},
                    ],
                },
                {
                    "id": "locator3d_core",
                    "title": "3D 定位核心与 NDT（jarvis/locator/locator3d.json）",
                    "source": "file",
                    "file": "jarvis/locator/locator3d.json",
                    "effect": "restart_urobot",
                    "fields": [
                        {"path": "lidar_model", "name_zh": "3D 雷达型号", "desc_zh": "如 livox-mid360s / robosense-helios", "type": "string"},
                        {"path": "livox-mid360.blind_range_m", "name_zh": "Mid360 盲区距离", "desc_zh": "近距剔除半径", "unit": "m", "type": "double", "ranges": [0.0, 5.0]},
                        {"path": "livox-mid360.maximum_range_m", "name_zh": "Mid360 最大匹配距离", "desc_zh": "远距截断半径", "unit": "m", "type": "double", "ranges": [5.0, 200.0]},
                        {"path": "livox-mid360.scan_voxel_size_m", "name_zh": "输入点云体素网格", "desc_zh": "降采样分辨率", "unit": "m", "type": "double", "ranges": [0.05, 2.0]},
                        {"path": "ndt.coarse_resolution_m", "name_zh": "NDT 粗配准分辨率", "desc_zh": "大范围初始搜索网格", "unit": "m", "type": "double", "ranges": [0.2, 5.0]},
                        {"path": "ndt.fine_resolution_m", "name_zh": "NDT 精配准分辨率", "desc_zh": "稳态跟踪精细网格", "unit": "m", "type": "double", "ranges": [0.1, 3.0]},
                        {"path": "ndt.scan_voxel_size_m", "name_zh": "NDT 扫描体素尺寸", "unit": "m", "type": "double", "ranges": [0.05, 2.0]},
                        {"path": "ndt.map_voxel_size_m", "name_zh": "NDT 地图体素尺寸", "unit": "m", "type": "double", "ranges": [0.05, 2.0]},
                        {"path": "ndt.thread_count", "name_zh": "NDT 并行线程数", "desc_zh": "建议不超过 CPU 物理核数一半", "type": "int", "ranges": [1, 16]},
                        {"path": "localization.global_match_min_translation_m", "name_zh": "全局匹配触发位移", "unit": "m", "type": "double", "ranges": [0.05, 5.0]},
                        {"path": "localization.maximum_translation_correction_m", "name_zh": "单次最大平移修正", "unit": "m", "type": "double", "ranges": [0.1, 10.0]},
                        {"path": "features.enable_overlap_gate", "name_zh": "启用点云重叠门控", "type": "bool"},
                        {"path": "features.enable_pose_persistence", "name_zh": "启用停机位姿持久化", "desc_zh": "重启后自动继承上次位姿", "type": "bool"},
                        {"path": "features.enable_recovery", "name_zh": "启用丢定位自动恢复", "type": "bool"},
                    ],
                },
            ],
        },
        {
            "id": "speed",
            "title": "速度限位",
            "subtitle": "底盘极速、循迹空/满载速度与导航限速",
            "icon": "speed",
            "previewFocus": None,
            "summaryKeys": [
                {"source": "runtime", "section": "robot", "key": "speed_trans_max", "label": "底盘极速", "unit": "mm/s"},
                {"source": "file", "file": "service/flttask.json", "path": "follow.maxVel", "label": "空载循迹", "unit": "mm/s"},
                {"source": "file", "file": "service/flttask.json", "path": "follow.maxVelLoad", "label": "满载循迹", "unit": "mm/s"},
            ],
            "groups": [
                {
                    "id": "speed_robot",
                    "title": "底盘物理限速（robot）",
                    "source": "runtime",
                    "section": "robot",
                    "effect": "restart_urobot",
                    "fields": [
                        {"key": "speed_trans_max"},
                        {"key": "speed_trans_acc"},
                        {"key": "speed_trans_dec"},
                        {"key": "speed_rotate_max"},
                        {"key": "speed_rotate_acc"},
                        {"key": "speed_rotate_dec"},
                    ],
                },
                {
                    "id": "speed_follow",
                    "title": "循迹作业限速（service/flttask.json · follow）",
                    "source": "file",
                    "file": "service/flttask.json",
                    "effect": "restart_urobot",
                    "fields": [
                        {"path": "follow.maxVel", "name_zh": "空载最大巡航速度", "desc_zh": "空载沿路线行驶上限", "unit": "mm/s", "type": "int", "ranges": [100, 2500]},
                        {"path": "follow.maxVelLoad", "name_zh": "载货最大巡航速度", "desc_zh": "载货沿路线行驶上限", "unit": "mm/s", "type": "int", "ranges": [100, 2000]},
                        {"path": "follow.MaxSpeedPayload", "name_zh": "重载速度上限", "desc_zh": "满载保护限速", "unit": "mm/s", "type": "int", "ranges": [100, 2000]},
                        {"path": "follow.maxBackVel", "name_zh": "最大倒车速度", "desc_zh": "后退行驶上限", "unit": "mm/s", "type": "int", "ranges": [100, 1500]},
                        {"path": "follow.bezier_vel", "name_zh": "弯道贝塞尔速度", "desc_zh": "过弯曲线限速", "unit": "mm/s", "type": "int", "ranges": [100, 1500]},
                        {"path": "follow.neargoal_vel", "name_zh": "近目标减速速度", "desc_zh": "接近终点前的平稳减速上限", "unit": "mm/s", "type": "int", "ranges": [50, 1200]},
                        {"path": "follow.minlv", "name_zh": "最低运行线速度", "desc_zh": "爬行防停滞下限", "unit": "mm/s", "type": "int", "ranges": [20, 500]},
                        {"path": "follow.useMpc", "name_zh": "启用 MPC 循迹", "desc_zh": "使用模型预测控制跟踪路径", "type": "bool"},
                    ],
                },
                {
                    "id": "speed_nav",
                    "title": "导航限速与到位容差（algo/nav.json）",
                    "source": "file",
                    "file": "algo/nav.json",
                    "effect": "restart_urobot",
                    "fields": [
                        {"path": "limit_run_linear_max_vel", "name_zh": "导航运行最大线速", "unit": "mm/s", "type": "int", "ranges": [100, 3000]},
                        {"path": "limit_run_linear_acceleration", "name_zh": "导航运行线加速度", "unit": "mm/s²", "type": "int", "ranges": [50, 3000]},
                        {"path": "limit_run_linear_deceleration", "name_zh": "导航运行线减速度", "unit": "mm/s²", "type": "int", "ranges": [50, 3000]},
                        {"path": "limit_run_rotate_max_vel", "name_zh": "导航运行最大角速", "unit": "°/s", "type": "int", "ranges": [5, 180]},
                        {"path": "limit_goal_linear_max_vel", "name_zh": "近目标最大线速", "unit": "mm/s", "type": "int", "ranges": [50, 2000]},
                        {"path": "limit_goal_rotate_max_vel", "name_zh": "近目标最大角速", "unit": "°/s", "type": "int", "ranges": [5, 120]},
                        {"path": "goal_distance_tolerance", "name_zh": "到位距离容差", "unit": "mm", "type": "int", "ranges": [5, 500]},
                        {"path": "goal_angle_tolerance", "name_zh": "到位角度容差", "unit": "°", "type": "double", "ranges": [0.5, 30]},
                    ],
                },
            ],
        },
    ]


def enrich_runtime_item(section: str, key: str, raw_meta: dict[str, Any]) -> dict[str, Any]:
    """用本地词典补全车端缺失的 name_zh / desc_zh / unit / ranges。"""
    out = dict(raw_meta)
    sec_dict = RUNTIME_PARAM_META.get(section) or {}
    fallback = sec_dict.get(key) or {}
    if not str(out.get("name_zh") or "").strip() and fallback.get("name_zh"):
        out["name_zh"] = fallback["name_zh"]
    if not str(out.get("desc_zh") or "").strip() and fallback.get("desc_zh"):
        out["desc_zh"] = fallback["desc_zh"]
    if not out.get("unit") and fallback.get("unit"):
        out["unit"] = fallback["unit"]
    existing_ranges = out.get("ranges")
    if (not isinstance(existing_ranges, list) or len(existing_ranges) < 2) and fallback.get("ranges"):
        out["ranges"] = list(fallback["ranges"])
    sec_meta = RUNTIME_SECTION_META.get(section) or {}
    out["effect"] = sec_meta.get("effect") or "restart_urobot"
    return out
