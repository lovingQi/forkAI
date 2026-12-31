"""规则意图解析：正则规则 1:1 迁移 intent.ts。

norm() 去空白与标点（保留大小写，英文站点名保真）；匹配统一 re.IGNORECASE；
规则顺序与 TS 版 RULES 数组完全一致（先匹配先赢）。
返回 dict：{"name": ..., "slots": {...}, "raw_text": ...}。
"""
import re

MOTION_INTENTS = [
    "MOVE_FWD",
    "MOVE_BACK",
    "TURN_LEFT",
    "TURN_RIGHT",
    "DRIVE_COMBINED",
    "SPEED_UP",
    "SPEED_DOWN",
    "SPEED_SET",
]

# 货叉升降与伸缩按"运动级"处理：需要现场锁 + cabin 通道需唤醒武装（与 MOTION 一致）
FORK_INTENTS = [
    "FORK_LIFT_UP",
    "FORK_LIFT_DOWN",
    "FORK_LIFT_TO",
    "FORK_LIFT_DELTA",
    "FORK_EXTEND_OUT",
    "FORK_EXTEND_IN",
    "FORK_EXTEND_TO",
    "FORK_EXTEND_DELTA",
]

# TASK_* 全部按运动级：needs_site + cabin 需唤醒
TASK_INTENTS = ["TASK_HEAD", "TASK_FOLLOW_BACK", "TASK_GET_PALLET", "TASK_CHARGE", "TASK_RESET"]


# ASR 同音误识别纠偏表：piper/真人说出的部分指令词被 14M 小模型稳定识别为同音词
# （如 电量→掂量、前进→前经），对固定指令词表在 parse_intent 前做确定性纠偏。
# 注意：长词优先（replace 顺序按 key 长度降序排列，避免短词先替换破坏长词）。
ASR_CORRECTIONS = {
    # 货叉
    "身体或差": "升起货叉", "身体货叉": "升起货叉", "方侠或差": "放下货叉",
    "方侠货叉": "放下货叉", "灯下锅菜": "放下货叉", "或差": "货叉", "货差": "货叉", "锅菜": "货叉",
    "差池": "叉尺",
    # 数字单位
    "号米": "毫米", "万毫米": "毫米", "一百五十": "150", "九十": "90", "就十": "90", "就时": "90",
    # 点动
    "掂量": "电量", "前经": "前进", "作战": "左转", "高晨": "后退", "夫妻": "后退",
    # 任务
    "同类点": "A点", "低点": "B点", "地点": "B点", "站板": "栈板", "站吧": "栈板", "暂板": "栈板",
    "占板": "栈板", "自动举过": "自动取货", "放火": "放货",
    # 唤醒（玖物 同音字组已在 match_wake_word 等价组覆盖，此处兜底）
    "九屋": "玖物", "九乌": "玖物", "九五": "玖物",
    # 任务流
    "也是流程": "演示流程", "单凭任务": "暂停任务", "身体愿意": "暂停任务", "三庭任务": "暂停任务",
}


_CN_DIGITS = {
    "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_P_HOMOPHONE_RE = re.compile(r"(?<![A-Za-z0-9])[批皮劈匹屁]\s*([0-9]+|[一二三四五六七八九十零两]+)")
_P_CN_NUM_RE = re.compile(r"(?<![A-Za-z])([Pp])\s*([一二三四五六七八九十零两]+)")
# 动词上下文下的高频点位同音纠偏（仅在导航/运送动词后生效，避免误伤普通词）
_CTX_P1_BIYAO_RE = re.compile(r"(去|到|前往|运往|运回|送到|回到|往|望)辟谣")
_CTX_P6_PILIAO_RE = re.compile(r"(去|到|前往|运往|运回|送到|回到|往)批料")


def _cn_num_to_digits(token: str) -> str:
    """将简单中文数字（如 一、四、十、十二、二十三）转为阿拉伯数字串；已是数字则原样返回。"""
    if token.isdigit():
        return token
    if "十" in token:
        parts = token.split("十", 1)
        tens = _CN_DIGITS.get(parts[0], 1) if parts[0] else 1
        ones = _CN_DIGITS.get(parts[1], 0) if parts[1] else 0
        if (parts[0] and parts[0] not in _CN_DIGITS) or (parts[1] and parts[1] not in _CN_DIGITS):
            return token
        return str(tens * 10 + ones)
    if all(ch in _CN_DIGITS for ch in token):
        return "".join(str(_CN_DIGITS[ch]) for ch in token)
    return token


def correct_asr(text: str) -> str:
    # 长词优先替换，避免短词先命中破坏长词（如"或差"先于"身体或差"）
    for wrong in sorted(ASR_CORRECTIONS, key=len, reverse=True):
        text = text.replace(wrong, ASR_CORRECTIONS[wrong])
    # 站点编号同音纠偏：星辰等 ASR 常把「P6/P4」听成「批6/皮4」或「P六」；动词上下文下「辟谣→P1」「批料→P6」
    text = _CTX_P1_BIYAO_RE.sub(
        lambda m: f"{'前往' if m.group(1) == '望' else m.group(1)}P1",
        text,
    )
    text = _CTX_P6_PILIAO_RE.sub(lambda m: f"{m.group(1)}P6", text)
    text = _P_HOMOPHONE_RE.sub(lambda m: f"P{_cn_num_to_digits(m.group(1))}", text)
    text = _P_CN_NUM_RE.sub(lambda m: f"{m.group(1)}{_cn_num_to_digits(m.group(2))}", text)
    return text


def norm(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    # 删标点，但保留小数点（前后都是数字的 . 如 1.5米），否则 1.5→15 出错
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", "", text)  # 删非小数点
    text = re.sub(r"[，,。!！？?]", "", text)
    return text


def _slot_speed_set(m: re.Match) -> dict:
    # n = 点动 trans 幅度 mm/s（配置上限 1000）；规则层先截到 1000，router 再按 cfg 夹紧
    return {"n": min(1000, int(m.group(1) or m.group(0)))}


def _bare_station(name: str) -> str:
    """剥尾部「站点/点」，保留「区」。大小写留给下发前按地图匹配。"""
    s = (name or "").strip()
    s = re.sub(r"站点$", "", s)
    s = re.sub(r"点$", "", s)
    return s


def _slot_goto(m: re.Match) -> dict:
    return {"goal": _bare_station(m.group(1) or "")}


# 长度单位 → mm 换算（FORK_LIFT_TO slot 统一成毫米）
_UNIT_TO_MM = {"毫米": 1, "mm": 1, "厘米": 10, "cm": 10, "米": 1000, "m": 1000}


def _slot_fork_to(m: re.Match) -> dict:
    value = float(m.group(1))
    unit = (m.group(2) or "毫米").lower()
    mm = value * _UNIT_TO_MM.get(unit, 1)
    return {"n": int(mm + 0.5)}


_DEFAULT_FORK_DELTA_MM = 50


def _slot_fork_lift_delta(m: re.Match) -> dict:
    """FORK_LIFT_DELTA：相对升降量（mm，升正降负；无数字时默认 ±50mm）。"""
    groups = m.groups()
    sign = -1 if re.search(r"降|低|放", m.group(0)) else 1
    if len(groups) >= 1 and groups[0]:
        value = float(groups[0])
        unit = (groups[1] if len(groups) >= 2 and groups[1] else "毫米").lower()
        mm = int(value * _UNIT_TO_MM.get(unit, 1) + 0.5)
        return {"delta": sign * mm}
    return {"delta": sign * _DEFAULT_FORK_DELTA_MM}


def _slot_fork_extend_delta(m: re.Match) -> dict:
    """FORK_EXTEND_DELTA：相对伸缩量（mm，伸正缩负；无数字时默认 ±50mm）。"""
    groups = m.groups()
    sign = -1 if re.search(r"收|缩|后缩", m.group(0)) else 1
    if len(groups) >= 1 and groups[0]:
        value = float(groups[0])
        unit = (groups[1] if len(groups) >= 2 and groups[1] else "毫米").lower()
        mm = int(value * _UNIT_TO_MM.get(unit, 1) + 0.5)
        return {"delta": sign * mm}
    return {"delta": sign * _DEFAULT_FORK_DELTA_MM}


def _slot_head(m: re.Match) -> dict:
    """TASK_HEAD：角度（左/逆时针为正，右/顺时针为负；无方向默认正）；掉头=180；无角度 → {}。"""
    if m.re.pattern == r"掉头":
        return {"angle": 180}
    direction = None
    value = None
    for g in m.groups():
        if g in ("左", "右", "顺时针", "逆时针"):
            direction = g
        elif g and re.fullmatch(r"\d+(\.\d+)?", g):
            value = float(g)
    if value is None:
        return {}
    # 左正右负；逆时针=正、顺时针=负（与真车实测一致）
    angle = -value if direction in ("右", "顺时针") else value
    return {"angle": int(angle) if angle == int(angle) else angle}


def _slot_follow_back(m: re.Match) -> dict:
    """TASK_FOLLOW_BACK：起止点剥尾部「站点/点」（与 GOTO 一致，对齐地图 PathPoint）；
    「区」保留；大小写下发前再按地图匹配。
    起点/终点组先剥重复引导介词（"从从A点到到B点"容错）；
    带 盲叉|叉取|取货 时 get_pallet=true。"""
    slots = {}
    groups = [g for g in m.groups() if g]
    if len(groups) >= 2:
        start = re.sub(r"^(从|自)+", "", groups[0])
        target = re.sub(r"^(到|去|往)+", "", groups[1])
        slots["start_name"] = _bare_station(start)
        slots["target_name"] = _bare_station(target)
    if re.search(r"盲叉|叉取|取货", m.string):
        slots["get_pallet"] = True
    return slots


def _slot_charge(m: re.Match) -> dict:
    """TASK_CHARGE：goal = 充电桩名（含"充电桩/充电站"后缀，如 "1号充电桩"）；无桩名时返回 {}（默认 auto）。"""
    groups = [g for g in m.groups() if g]
    if len(groups) >= 2:
        return {"goal": groups[0] + groups[1]}
    if groups:
        return {"goal": groups[0]}
    return {}


def _slot_reset(m: re.Match) -> dict:
    """TASK_RESET：提及货叉/叉尺复位时 needforkreset=True，否则 False。"""
    if re.search(r"货叉|叉尺", m.string):
        return {"needforkreset": True}
    return {}


def _slot_flow_name(m: re.Match) -> dict:
    """FLOW_START：流程名剥首尾「任务流|任务|流程」引导词（group2=名称）。"""
    name = m.group(2) or ""
    name = re.sub(r"^(?:任务流|任务|流程)+", "", name)
    name = re.sub(r"(?:任务流|任务|流程)+$", "", name)
    return {"name": name}


RULES = [
    # CONFIRM/CANCEL 必须在 STOP 之前："停止确认" 含 "停止"，先匹配先赢；允许重复确认（如「确认确认确认」）
    {"name": "CONFIRM", "patterns": [r"^(?:确认|是的|好的?|执行|对的?)+$"]},
    {"name": "CANCEL", "patterns": [r"^(取消|算了|不用了|停止确认)$"]},
    # 故障/报错确认（对应 /api/flow-engine/ack-failure；"确认报错"不与全匹配 CONFIRM 冲突）
    {
        "name": "ACK_FAILURE",
        "patterns": [
            r"^(?:我)?知道了$",
            r"^(?:确认|清除|消除|关闭)报错$",
            r"^(?:清除|消除)故障$",
            r"^消警$",
        ],
    },
    # 车前现场锁语音控制（SITE_UNLOCK 仅车端本机 Kiosk 免码生效，远程端在 executor 拦截；SITE_LOCK 仅持有者或本机可释放）
    {
        "name": "SITE_UNLOCK",
        "patterns": [
            r"^(?:请|帮我|给我)?(?:现场)?解锁(?:现场)?$",
            r"^(?:请|帮我|给我)?(?:获取|取得|接管|拿回|抢占)(?:现场)?控制权$",
        ],
    },
    {
        "name": "SITE_LOCK",
        "patterns": [
            r"^(?:请|帮我|给我)?(?:锁定|锁上|锁住)(?:现场)?$",
            r"^(?:请|帮我|给我)?(?:结束|退出|关闭)现场$",
            r"^(?:请|帮我|给我)?(?:释放|交出|归还|放弃|不要|不需要|不用)(?:现场)?控制权$",
        ],
    },
    # FLOW_* 流控意图：CANCEL 为全匹配不吞"取消任务"；"执行"单字归 CONFIRM（全匹配），
    # "执行XX" 才归 FLOW_START；排除「运行到/至/往/去」以免吞噬导航指令 GOTO_GOAL
    {"name": "FLOW_START", "patterns": [r"^(执行|开始|运行(?!到|至|往|去))(.+)$"], "slot": _slot_flow_name},
    {"name": "FLOW_PAUSE", "patterns": [r"^暂停(任务|任务流)$"]},
    {"name": "FLOW_RESUME", "patterns": [r"^继续(任务|任务流)$"]},
    {"name": "FLOW_CANCEL", "patterns": [r"^取消(任务|任务流)$"]},
    {"name": "STOP", "patterns": [r"停止", r"停下", r"停车", r"急停", r"停住", r"快停", r"^停$"]},
    # TASK_HEAD 必须在 TURN_LEFT/RIGHT 之前：带"度"的转向是原地旋转任务，
    # 无角度的连续转向仍走 TURN_*（点动），两者零冲突（有"度"才命中 TASK_HEAD）。
    # 顺/逆时针须整句命中，否则「转90度」命中后残余「顺时针」会逼走 LLM 误成 TURN_RIGHT。
    {
        "name": "TASK_HEAD",
        "patterns": [
            r"(顺时针|逆时针)(?:旋转|转)(\d+(?:\.\d+)?)度",
            r"原地(?:旋转|转)(?:向)?(左|右)?(\d+(?:\.\d+)?)?度?",
            r"(向)?(左|右)?转(\d+(?:\.\d+)?)度",
            r"掉头",
        ],
        "slot": _slot_head,
    },
    # 叉尺查询必须在 FORK_EXTEND_* 之前（避免"货叉伸出多少"误触伸叉）
    {
        "name": "QUERY_FORK_EXTEND",
        "patterns": [
            r"叉尺(?:多少|多长|位置|距离|在哪)",
            r"(?:货叉|叉尺)(?:伸出|前移|伸缩)(?:了)?(?:多少|多长|多远)",
        ],
    },
    # 货叉伸缩须在 MOVE_FWD/MOVE_BACK 与 FORK_LIFT_* 之前（避免"往前伸一点/往后缩一点"误触点动）
    {
        "name": "FORK_EXTEND_TO",
        "patterns": [
            r"(?:货叉|叉尺)?(?:伸出|前移|推出|收回|缩回|后缩)(?:到|至|为)(\d+(?:\.\d+)?)(毫米|mm|厘米|cm|米|m)?",
            r"(?:叉尺|前移|伸缩)调(?:到|至|为)?(\d+(?:\.\d+)?)(毫米|mm|厘米|cm|米|m)?",
        ],
        "slot": _slot_fork_to,
    },
    {
        "name": "FORK_EXTEND_DELTA",
        "patterns": [
            r"(?:货叉|叉尺)?(?:再)?(?:伸出|前移|推出|伸)(?!到|至|为)(\d+(?:\.\d+)?)(毫米|mm|厘米|cm|米|m)?",
            r"(?:货叉|叉尺)?(?:再)?(?:收回|缩回|后缩|缩|收)(?!到|至|为)(\d+(?:\.\d+)?)(毫米|mm|厘米|cm|米|m)?",
            r"(?:货叉|叉尺)?(?:往前|向前)?(?:再)?(?:伸出?|前移|推出?)一?点点?",
            r"(?:货叉|叉尺)?(?:往回|向回|向后|往后)?(?:再)?(?:收回?|缩回?|后缩)一?点点?",
        ],
        "slot": _slot_fork_extend_delta,
    },
    {
        "name": "FORK_EXTEND_OUT",
        "patterns": [r"(?:货叉|叉尺)?(?:伸出|前移|推出)(?:货叉|叉尺)?", r"伸叉"],
    },
    {
        "name": "FORK_EXTEND_IN",
        "patterns": [r"(?:货叉|叉尺)?(?:收回|缩回|后缩)(?:货叉|叉尺)?", r"收叉"],
    },
    {"name": "MOVE_FWD", "patterns": [r"前进", r"往前", r"向前", r"走吧", r"^走$"]},
    {"name": "MOVE_BACK", "patterns": [r"后退", r"往后", r"向后", r"倒车"]},
    {"name": "TURN_LEFT", "patterns": [r"左转", r"向左", r"往左"]},
    {"name": "TURN_RIGHT", "patterns": [r"右转", r"向右", r"往右"]},
    # 货叉相对微调必须在 FORK_LIFT_UP/DOWN/TO 之前："升一点/降一点/再升50毫米"走相对增量
    {
        "name": "FORK_LIFT_DELTA",
        "patterns": [
            r"(?:货叉)?(?:再)?(?:升|上升|升高|抬|抬高)(?!到|至|为)(\d+(?:\.\d+)?)(毫米|mm|厘米|cm|米|m)?",
            r"(?:货叉)?(?:再)?(?:降|下降|降低|放低)(?!到|至|为)(\d+(?:\.\d+)?)(毫米|mm|厘米|cm|米|m)?",
            r"(?:货叉)?(?:再)?(?:升|抬|高)一?点点?",
            r"(?:货叉)?(?:再)?(?:降|放|低)一?点点?",
        ],
        "slot": _slot_fork_lift_delta,
    },
    # 货叉意图须在 SPEED_SET 之前：FORK_LIFT_TO 的 "调到150毫米" 会被
    # SPEED_SET 的 /速度(?:调到|设为|到)?(\d{1,3})%?/ 之外规则误吞的风险点在于
    # 裸 "调到210"，因此货叉规则要求带 升/降 字眼、或 "货叉调"、或带长度单位；
    # SPEED_SET 保留 "速度" 前缀或 % 号，两者不冲突。
    {"name": "FORK_LIFT_UP",
     "patterns": [r"升起|上升|抬起来?|升叉"]},
    {"name": "FORK_LIFT_DOWN",
     "patterns": [r"放下|下降|降下来?|降叉"]},
    {
        "name": "FORK_LIFT_TO",
        "patterns": [
            r"(?:升|降)(?:到|至|为)(\d+(?:\.\d+)?)(毫米|mm|厘米|cm|米|m)?",
            r"货叉调(?:到|至|为)?(\d+(?:\.\d+)?)(毫米|mm|厘米|cm|米|m)?",
            r"调(?:到|至|为)?(\d+(?:\.\d+)?)(毫米|mm|厘米|cm|米|m)",
        ],
        "slot": _slot_fork_to,
    },
    {
        "name": "SPEED_SET",
        # n 为 trans 幅度 mm/s（默认 500、上限 1000）
        "patterns": [r"速度(?:调到|设为|到)?(\d{1,4})%?", r"(\d{1,4})\s*%"],
        "slot": _slot_speed_set,
    },
    {"name": "SPEED_UP", "patterns": [r"快点", r"加速", r"快一点"]},
    {"name": "SPEED_DOWN", "patterns": [r"慢点", r"减速", r"慢一点"]},
    # TASK_GET_PALLET / TASK_FOLLOW_BACK 必须在 GOTO_GOAL 之前：
    # "从A点去B点" 含 "去B点" 会被 GOTO 吞掉；GOTO 的 "去X" 无 "从" 不受影响
    {"name": "TASK_GET_PALLET",
     "patterns": [r"识别栈板", r"栈板识别", r"相机取货", r"自动取货", r"叉取栈板", r"栈板取货"]},
    {
        "name": "TASK_FOLLOW_BACK",
        "patterns": [
            r"从(.+?)到(.+)$",
            r"从(.+?)去(.+)$",
            r"盲叉(?:取货)?",  # 含「取货」以免残余实词被送去 LLM 收成 TASK_GET_PALLET
        ],
        "slot": _slot_follow_back,
    },
    # 复位任务（含纯任务复位与带货叉复位）
    {
        "name": "TASK_RESET",
        "patterns": [
            r"(?:任务)?复位(?:并|同时|和|带)?(?:货叉|叉尺)复位",
            r"(?:货叉|叉尺)复位",
            r"复位(?:货叉|叉尺)",
            r"复位任务",
            r"任务复位",
            r"^复位$",
        ],
        "slot": _slot_reset,
    },
    # 充电状态/时长查询必须在 TASK_CHARGE 之前（避免"充电多长时间了/现在在充电吗"被 TASK_CHARGE 的 r"充电" 误触发去充电）
    {
        "name": "QUERY_CHARGE_DURATION",
        "patterns": [
            r"(?:已经?)?充电(?:了)?(?:多长时间|多久|时间|时长|几分钟|几小时|几个小时)了?",
            r"(?:已经?)?充了?(?:多长时间|多久|几分钟|几小时|几个小时)了?",
            r"(?:你)?(?:现在|当前|目前)?(?:在不在|有没有在?|是不是在?|是否(?:正在)?)充电(?:吗|呢|么)?",
            r"(?:你)?(?:现在|当前|目前)?(?:正)?在充电(?:吗|呢|么)",
            r"(?:查一下?|查询|看看)?充电状态",
        ],
    },
    # 语音「回充/去充电/充电」统一收口到 TASK_CHARGE（无桩名默认 goal=auto，弃用老 dock）
    {
        "name": "TASK_CHARGE",
        "patterns": [r"去(.+?)(充电桩|充电站)充电", r"去(.+?)充电", r"回充", r"去充电", r"充电"],
        "slot": _slot_charge,
    },
    {"name": "IDLE", "patterns": [r"空闲", r"待机"]},
    # 点位查询必须在 GOTO_GOAL 之前（避免"能去哪些点"被 GOTO_GOAL 误吞）
    {
        "name": "QUERY_MAP_POINTS",
        "patterns": [
            r"(?:地图)?(?:都有|有)(?:哪些|什么|几个)(?:点位|站点|点)",
            r"地图(?:点位|站点)",
            r"(?:点位|站点)列表",
            r"能去(?:哪些|什么)(?:点位|站点|点|地方)",
        ],
    },
    {
        "name": "GOTO_GOAL",
        "patterns": [
            r"去(?:往|到)?(.+?)(?:站点|点)?$",
            r"前往(.+)$",
            r"运行(?:到|至|往)(.+)$",
            r"^到(.+?)(?:站点|点)?$",
        ],
        "slot": _slot_goto,
    },
    # 定位查询必须在 QUERY_MODE / QUERY_STATUS 之前（"定位模式/定位状态/定位怎么样"）
    {
        "name": "QUERY_LOCALIZATION",
        "patterns": [
            r"定位(?:怎么样|正常吗|好不好|分(?:多少)?|分数|质量|状态|模式)",
        ],
    },
    {"name": "QUERY_BATTERY", "patterns": [r"电量(?:多少|还剩多少|还有多少)?", r"还有多少电", r"电池"]},
    {"name": "QUERY_MODE", "patterns": [r"什么模式", r"当前模式", r"模式"]},
    {"name": "QUERY_POSE", "patterns": [r"位置", r"在哪", r"坐标"]},
    {"name": "QUERY_FORK_HEIGHT", "patterns": [r"叉高(?:多少)?", r"货叉多高", r"货叉高度"]},
    {"name": "QUERY_MOTOR", "patterns": [r"电机", r"使能"]},
    # QUERY_SPEED：必须带"多少|多快"等疑问词，与 SPEED_UP/DOWN/SET 零冲突
    {"name": "QUERY_SPEED", "patterns": [r"速度多少", r"当前速度", r"多快", r"跑多快"]},
    {"name": "QUERY_TASK", "patterns": [r"什么任务", r"当前任务", r"在干(嘛|什么)", r"任务进度", r"执行到哪"]},
    {"name": "QUERY_STATUS", "patterns": [r"车况(?:怎么样)?", r"车辆状态", r"车怎么样", r"状态怎么样", r"^状态$"]},
    # QUERY_ALARM_EXPLAIN 必须在 QUERY_ALARM 之前："怎么了/为什么停"归解释类；
    # QUERY_ALARM 只保留 告警/报警 的状态播报
    {"name": "QUERY_ALARM_EXPLAIN",
     "patterns": [r"为什么停", r"怎么回事", r"怎么了", r"报警原因", r"什么故障", r"为啥停", r"怎么不走了", r"啥原因", r"什么原因"]},
    {"name": "QUERY_ALARM", "patterns": [r"告警", r"报警"]},
]


def parse_intent_rule(raw_text: str) -> dict:
    text = norm(raw_text)
    if not text:
        return {"name": "UNKNOWN", "slots": {}, "raw_text": raw_text, "span": (0, 0)}
    for rule in RULES:
        for pattern in rule["patterns"]:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                slot_fn = rule.get("slot")
                return {
                    "name": rule["name"],
                    "slots": slot_fn(m) if slot_fn else {},
                    "raw_text": raw_text,
                    # 命中区间（norm 后文本上的 span），router 用于复合指令覆盖率判断
                    "span": m.span(),
                }
    return {"name": "UNKNOWN", "slots": {}, "raw_text": raw_text, "span": (0, 0)}


# 唤醒词同音字等价组：ASR 常把 "玖物玖物" 识别成 "九屋九物/九乌九物" 等同音串，
# 匹配与剥离都按等价组做字符类模糊匹配（与 TS 版收编 "九物九物" 同一思路，更通用）。
WAKE_HOMOPHONE_GROUPS = [
    set("玖九酒久9"),
    set("物屋乌五务舞武5"),
]


def _wake_char_pattern(ch: str) -> str:
    for g in WAKE_HOMOPHONE_GROUPS:
        if ch in g:
            return "[" + "".join(sorted(g)) + "]"
    return re.escape(ch)


def wake_word_pattern(wake_word: str) -> str:
    """唤醒词 → 同音字字符类正则；字符间允许可选空白/逗号（对齐 TS 玖物[，,]?玖物）。"""
    chars = norm(wake_word)
    return r"[\s，,]?".join(_wake_char_pattern(c) for c in chars)


def match_wake_word(raw_text: str, wake_words: list) -> bool:
    text = norm(raw_text)
    return any(re.search(wake_word_pattern(w), text, re.IGNORECASE) for w in wake_words)
