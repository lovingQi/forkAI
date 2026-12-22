"""FlowJSON 结构定义与校验（步骤35；扩展循环任务支持）。

结构：
    {
      "id": "uuid", "name": "标准取货流程",
      "entry": "n1",                                # 可选；成环循环流时指定起点节点
      "loop": {"max_iterations": 0},                # 可选；0=无限循环，1..999=指定轮次
      "nodes": [{"id": "n1", "type": "focklift|forkextend|head|follow_back|get_pallet|charge|drive|auto_drive|wait",
                 "params": {...}}],
      "edges": [{"from": "n1", "to": "n2", "on": "success|fail"}],
      "parallel_groups": [["n3", "n4"]],           # 可选
      "options": {"node_timeout_s": 120}            # 可选，覆盖 config taskflow 段
    }

- drive 节点（流程内定时点动）：params {trans, rot, speed, duration_s}，
  直接 jarvis.control('drive') → sleep(duration) → control('stop')，不走 watchdog
- auto_drive 节点（前往点位）：params {goal_name}，必须非空
- wait 节点（停留等待）：params {time}，整数秒，0–3600，-1 为一直等待
- 可选 "meta"（车载屏任务标记等），引擎不读取
- 无环流入口节点 = 无入边的节点（必须恰好 1 个，并行组视作整体）；
  循环流通过 entry 指定起点（未指定时若无入度 0 节点则默认取首个节点单元）
"""
import math

from ..tasks.schemas import TASK_SCHEMAS

NODE_TYPES = {"focklift", "forkextend", "head", "follow_back", "get_pallet", "charge", "drive", "auto_drive", "wait"}
WAIT_MAX_S = 3600
LOOP_MAX_ITERATIONS = 999
FORK_EXTEND_HARD_MAX_MM = 2000

# route cmd → tasks/schemas.py 的意图名（复用其 required 参数定义）
_CMD_INTENT = {
    "head": "TASK_HEAD",
    "follow_back": "TASK_FOLLOW_BACK",
    "get_pallet": "TASK_GET_PALLET",
    "charge": "TASK_CHARGE",
}
_FOCKLIFT_REQUIRED = ["pos"]


def validate(flow) -> list:
    """返回错误列表（空 = 合法）。"""
    errors: list = []
    if not isinstance(flow, dict):
        return ["flow 必须是对象"]
    nodes = flow.get("nodes")
    edges = flow.get("edges") or []
    groups = flow.get("parallel_groups") or []
    if not isinstance(nodes, list) or not nodes:
        return ["nodes 不能为空"]
    if not isinstance(edges, list):
        return ["edges 必须是数组"]
    if not isinstance(groups, list):
        return ["parallel_groups 必须是数组"]

    loop_cfg = flow.get("loop")
    if loop_cfg is not None:
        if not isinstance(loop_cfg, dict):
            errors.append("loop 必须是对象")
        else:
            mi = loop_cfg.get("max_iterations")
            if mi is not None:
                if isinstance(mi, bool) or not isinstance(mi, int) or not (0 <= mi <= LOOP_MAX_ITERATIONS):
                    errors.append(f"loop.max_iterations 必须为 0（无限）或 1–{LOOP_MAX_ITERATIONS} 的整数")

    ids: list = []
    for n in nodes:
        if not isinstance(n, dict):
            errors.append("节点必须是对象")
            continue
        nid, ntype = n.get("id"), n.get("type")
        params = n.get("params") or {}
        if not nid:
            errors.append("节点缺 id")
            continue
        if nid in ids:
            errors.append(f"节点 id 重复: {nid}")
        ids.append(nid)
        if ntype not in NODE_TYPES:
            errors.append(f"{nid}: 未知节点类型 {ntype!r}")
            continue
        if ntype == "drive":
            if params.get("duration_s") is None:
                errors.append(f"{nid}: drive 缺 required 参数 duration_s")
        elif ntype in ("focklift", "forkextend"):
            for p in _FOCKLIFT_REQUIRED:
                v = params.get(p)
                if v is None:
                    errors.append(f"{nid}: {ntype} 缺 required 参数 {p}")
                elif isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
                    errors.append(f"{nid}: {ntype} 参数 {p} 必须为有限数字")
                elif ntype == "forkextend" and not (0 <= float(v) <= FORK_EXTEND_HARD_MAX_MM):
                    errors.append(f"{nid}: forkextend 参数 pos 必须为 0–{FORK_EXTEND_HARD_MAX_MM} 的数字")
        elif ntype == "auto_drive":
            goal = params.get("goal_name")
            if not isinstance(goal, str) or not goal.strip():
                errors.append(f"{nid}: auto_drive 缺 required 参数 goal_name")
        elif ntype == "wait":
            t = params.get("time")
            if isinstance(t, bool) or not isinstance(t, int) or not (t == -1 or 0 <= t <= WAIT_MAX_S):
                errors.append(f"{nid}: wait 参数 time 必须为 -1 或 0–{WAIT_MAX_S} 的整数")
        else:
            schema = TASK_SCHEMAS[_CMD_INTENT[ntype]]
            for pname, spec in schema["params"].items():
                if spec.get("required") and params.get(pname) is None:
                    errors.append(f"{nid}: 缺 required 参数 {pname}")

    idset = set(ids)
    entry_id = flow.get("entry")
    if entry_id is not None and entry_id != "":
        if not isinstance(entry_id, str) or entry_id not in idset:
            errors.append(f"入口节点 entry 不存在: {entry_id}")
            entry_id = None

    out_count: dict = {}
    for e in edges:
        if not isinstance(e, dict):
            errors.append("边必须是对象")
            continue
        f, t, on = e.get("from"), e.get("to"), e.get("on")
        if f not in idset:
            errors.append(f"边 from 引用不存在: {f}")
        if t not in idset:
            errors.append(f"边 to 引用不存在: {t}")
        if f and t and f == t:
            errors.append(f"不允许节点自环连线: {f}->{t}")
        if on not in ("success", "fail"):
            errors.append(f"边 on 非法（须 success|fail）: {on}")
            continue
        key = (f, on)
        out_count[key] = out_count.get(key, 0) + 1
        if out_count[key] > 1:
            errors.append(f"节点 {f} 的 {on} 出边多于一条")

    member_of = _group_map(groups, idset, errors)
    units, adj, _members, entries = build_units(ids, edges, member_of)
    cycles = _find_cycles(units, adj)

    entry_unit = resolve_entry_unit(flow, units, member_of, entries, has_cycles=bool(cycles))
    if entry_unit is None:
        errors.append(f"入口节点必须恰好1个（并行组视作整体），当前 {len(entries)} 个: {sorted(entries)}")
    else:
        extra_entries = entries - {entry_unit}
        if extra_entries:
            errors.append(f"存在多个入口节点（请连接所有孤立节点）: {sorted(extra_entries)}")
        reachable = _reachable_units(entry_unit, adj)
        unreachable = [u for u in units if u not in reachable]
        if unreachable:
            errors.append(f"存在无法从起点到达的孤立节点或子环: {sorted(unreachable)}")

    return errors


def resolve_entry_unit(
    flow: dict,
    units: list,
    member_of: dict,
    entries: set,
    has_cycles: bool | None = None,
) -> str | None:
    """解析流程起点单元。

    优先级：
    1. 显式 flow["entry"]（节点 id 映射到对应单元）
    2. 唯一无入边单元（len(entries) == 1）
    3. 纯首尾相接循环流（len(entries) == 0 且成环）回退到首个单元 units[0]
    """
    entry_id = flow.get("entry") if isinstance(flow, dict) else None
    if isinstance(entry_id, str) and entry_id:
        u = f"g{member_of[entry_id]}" if entry_id in member_of else entry_id
        if u in units:
            return u
    if len(entries) == 1:
        return sorted(entries)[0]
    if len(entries) == 0 and has_cycles and units:
        return units[0]
    return None


def _reachable_units(start_unit: str, adj: dict) -> set:
    seen: set = set()
    stack = [start_unit]
    while stack:
        u = stack.pop()
        if u in seen or u not in adj:
            continue
        seen.add(u)
        for on in ("success", "fail"):
            v = adj[u].get(on)
            if v is not None and v not in seen:
                stack.append(v)
    return seen


def has_cycle(units: list, adj: dict, start_unit: str | None = None) -> bool:
    if start_unit is not None:
        reach = _reachable_units(start_unit, adj)
        sub_units = [u for u in units if u in reach]
        return bool(_find_cycles(sub_units, adj))
    return bool(_find_cycles(units, adj))


def _group_map(groups: list, idset: set, errors: list) -> dict:
    """节点 id → 组序号；校验引用存在且不重叠。"""
    member_of: dict = {}
    for gi, g in enumerate(groups):
        if not isinstance(g, list):
            errors.append(f"并行组 {gi} 必须是数组")
            continue
        for m in g:
            if m not in idset:
                errors.append(f"并行组成员不存在: {m}")
                continue
            if m in member_of:
                errors.append(f"并行组成员重叠: {m}")
                continue
            member_of[m] = gi
    return member_of


def build_units(ids: list, edges: list, member_of: dict):
    """把并行组缩成整体单元。

    返回 (units, adj, members, entries)：
    - units: 单元 key 列表（单节点=节点 id；并行组="g{序号}"）
    - adj: {unit: {"success": unit|None, "fail": unit|None}}（组级别取成员边的第一条）
    - members: {unit: [节点 id,...]}
    - entries: 无入边的单元集合
    """
    def unit_of(nid: str) -> str:
        return f"g{member_of[nid]}" if nid in member_of else nid

    units: list = []
    members: dict = {}
    for nid in ids:
        u = unit_of(nid)
        if u not in members:
            units.append(u)
            members[u] = []
        members[u].append(nid)

    adj: dict = {u: {"success": None, "fail": None} for u in units}
    indeg: dict = {}
    for e in edges:
        f_id, t_id = e.get("from"), e.get("to")
        if f_id not in member_of and f_id not in members:
            continue
        if t_id not in member_of and t_id not in members:
            continue
        a, b = unit_of(f_id), unit_of(t_id)
        if a == b:
            continue
        on = e.get("on")
        if on in ("success", "fail") and adj[a][on] is None:
            adj[a][on] = b
        indeg[b] = indeg.get(b, 0) + 1
    entries = {u for u in units if indeg.get(u, 0) == 0}
    return units, adj, members, entries


def _find_cycles(units: list, adj: dict) -> list:
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {u: WHITE for u in units}
    cycles: list = []

    def dfs(u: str) -> None:
        color[u] = GRAY
        for on in ("success", "fail"):
            v = adj[u][on]
            if v is None:
                continue
            if color.get(v) == GRAY:
                cycles.append(f"{u}->{v}")
            elif color.get(v) == WHITE:
                dfs(v)
        color[u] = BLACK

    for u in units:
        if color[u] == WHITE:
            dfs(u)
    return cycles
