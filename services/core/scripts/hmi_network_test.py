#!/usr/bin/env python3
"""车载屏网络设置单元测试。不调用本机 nmcli、netplan 或 Jarvis 样例参数。

用法（services/core 目录下）：.venv/bin/python scripts/hmi_network_test.py
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.hmi.network import (  # noqa: E402
    NetError,
    NetworkService,
    dbm_to_percent,
    netmask_prefix,
    reject_busy,
    signal_bars,
)

RESULTS = []
SCAN = """
BSS aa:bb:cc:dd:ee:01(on wlan0)
	capability: ESS Privacy (0x0011)
	signal: -70.00 dBm
	SSID: Shop
	RSN:	 * Authentication suites: PSK
BSS aa:bb:cc:dd:ee:02(on wlan0)
	capability: ESS Privacy (0x0011)
	signal: -40.00 dBm
	SSID: Shop
	RSN:	 * Authentication suites: PSK
BSS aa:bb:cc:dd:ee:03(on wlan0)
	capability: ESS (0x0001)
	signal: -60.00 dBm
	SSID: OpenNet
BSS aa:bb:cc:dd:ee:04(on wlan0)
	capability: ESS Privacy (0x0011)
	signal: -50.00 dBm
	SSID: Corp
	RSN:	 * Authentication suites: IEEE 802.1X
BSS aa:bb:cc:dd:ee:05(on wlan0)
	capability: ESS Privacy (0x0011)
	signal: -55.00 dBm
	SSID: WepNet
BSS aa:bb:cc:dd:ee:06(on wlan0)
	signal: -30.00 dBm
"""


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[NET] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


def run(argv, timeout=30):
    if argv[:3] == ["ip", "-j", "link"]:
        return 0, json.dumps([
            {"ifname": "lo"},
            {"ifname": "eth0"},
            {"ifname": "wlan0"},
        ]), ""
    if argv[:4] == ["ip", "-4", "-j", "addr"]:
        return 0, json.dumps([{"addr_info": [{"family": "inet", "local": "192.168.1.20", "prefixlen": 24}]}]), ""
    if argv[:3] == ["ip", "-4", "route"]:
        return 0, "default via 192.168.1.1 dev wlan0\n", ""
    if argv[:3] == ["ip", "link", "set"]:
        return 0, "", ""
    if argv[0] == "resolvectl":
        return 0, "Link 2 (wlan0): 8.8.8.8\n", ""
    if argv[0] == "iw" and "scan" in argv:
        return 0, SCAN, ""
    if argv[0] == "iw" and "link" in argv:
        return 0, "Connected to aa:bb:cc:dd:ee:02\n\tSSID: Shop\n", ""
    if argv[0] == "netplan":
        return 0, "", ""
    if argv[0] == "ping":
        return 1, "3 packets transmitted, 0 received, 100% packet loss\n", ""
    return 1, "", "unexpected"


def have(name: str) -> bool:
    return name in {"ip", "iw", "netplan", "ping", "resolvectl"}


def make(root: Path, with_iw=True, with_netplan=True) -> NetworkService:
    params = root / "params"
    params.mkdir(parents=True, exist_ok=True)
    (params / "info.json").write_text(json.dumps({
        "dock": {"auto_dock": "task:charge"},
        "network": {
            "network_interfacexxx": "wlp0s20f3",
            "lan": "ens33",
            "use_5G": True,
            "5G_metric": 1,
            "wireless_metric": 1000,
        },
    }), encoding="utf-8")
    (params / "service.json").write_text(json.dumps({
        "robot_name": "ubot-001",
        "robot_ip": "10.8.8.8",
    }), encoding="utf-8")
    tools = {"ip", "ping", "resolvectl"}
    if with_iw:
        tools.add("iw")
    if with_netplan:
        tools.add("netplan")
    return NetworkService(
        {"network": {"jarvisParamsDir": str(params), "wifiNetplanPath": str(root / "60-forkai-wifi.yaml")}},
        root,
        run=run,
        have=lambda name: name in tools,
        is_wireless=lambda name: name == "wlan0",
        sleep=lambda _seconds: None,
    )


def test_signal_and_mask() -> None:
    check("格数 0", signal_bars(0) == 0)
    check("格数 1", signal_bars(1) == 1 and signal_bars(25) == 1)
    check("格数 2", signal_bars(26) == 2 and signal_bars(50) == 2)
    check("格数 3", signal_bars(51) == 3 and signal_bars(75) == 3)
    check("格数 4", signal_bars(76) == 4 and signal_bars(100) == 4)
    check("dBm 换算", dbm_to_percent(-100) == 0 and dbm_to_percent(-50) == 100 and dbm_to_percent(-70) == 60)
    check("掩码前缀", netmask_prefix("255.255.255.0") == 24)
    bad_mask = False
    try:
        netmask_prefix("255.0.255.0")
    except NetError as exc:
        bad_mask = exc.code == "invalid_params"
    check("非法掩码", bad_mask)
    check("忙碌拒绝", reject_busy(True) == "busy" and reject_busy(False) is None)


def test_scan_and_files() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        svc = make(root)
        hotspots = svc.scan()["hotspots"]
        names = [item["ssid"] for item in hotspots]
        check("过滤热点", names == ["Shop", "OpenNet"], str(names))
        check("使用中排前", hotspots[0]["inUse"] and hotspots[0]["signal"] == 100, str(hotspots[0]))
        check("开放网络", hotspots[1]["security"] == "open" and hotspots[0]["security"] == "wpa")
        missing = make(root, with_iw=False)
        check("没有 iw", missing.status("")["scanAvailable"] is False)
        raised = False
        try:
            missing.scan()
        except NetError as exc:
            raised = exc.code == "iw_missing"
        check("扫描缺少 iw", raised)

        try:
            svc.set_priority("wifi")
            check("未保存静态不能优先 WiFi", False)
        except NetError as exc:
            check("未保存静态不能优先 WiFi", exc.code == "not_static")
        svc.save_wifi("Shop", "secret", "wpa", "192.168.1.50", "255.255.255.0", "192.168.1.1", "8.8.8.8")
        mode = (root / "60-forkai-wifi.yaml").stat().st_mode & 0o777
        check("netplan 权限", mode == 0o600, oct(mode))
        svc.set_priority("wifi")
        info = json.loads((root / "params" / "info.json").read_text(encoding="utf-8"))
        section = info["network"]
        check("优先只改三项", section["use_5G"] is False and section["wireless_metric"] == 1 and section["5G_metric"] == 1000)
        check("保留其他参数", info["dock"]["auto_dock"] == "task:charge" and section["lan"] == "ens33" and section["network_interfacexxx"] == "wlp0s20f3")
        check("写入无线网卡名", section["network_interface"] == "wlan0")
        svc.set_fiveg_interface("eth0")
        svc.set_fiveg_address("1.2.3.4")
        info = json.loads((root / "params" / "info.json").read_text(encoding="utf-8"))
        service = json.loads((root / "params" / "service.json").read_text(encoding="utf-8"))
        check("5G 网卡", info["network"]["5G_interface"] == "eth0" and info["network"]["use_5G"] is False)
        check("对外地址", service["robot_ip"] == "1.2.3.4" and service["robot_name"] == "ubot-001")
        state = svc.status("10.8.8.8")
        check("当前实际仍用启动时地址", state["actual"] == "5g" and svc.running_robot_ip == "10.8.8.8")
        check("5G 地址只读", state["fiveg"]["address"] == "192.168.1.20")
        try:
            svc.set_priority("5g")
        except NetError as exc:
            check("5G 优先", False, exc.code)
        else:
            info = json.loads((root / "params" / "info.json").read_text(encoding="utf-8"))
            check("5G 优先", info["network"]["use_5G"] is True and info["network"]["5G_metric"] == 1 and info["network"]["wireless_metric"] == 1000)
        ping = svc.ping("eth0", "8.8.8.8")
        check("ping 不通", ping["ok"] is False and ping["received"] == 0 and ping["transmitted"] == 3)
        no_plan = make(root, with_netplan=False)
        try:
            no_plan.connect("Shop", "secret", "wpa")
            check("没有 netplan", False)
        except NetError as exc:
            check("没有 netplan", exc.code == "netplan_missing")


def test_snapshot() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        svc = make(root)
        svc.connect("OpenNet", "", "open")
        snap = json.loads((root / "wifi-snapshot.json").read_text(encoding="utf-8"))
        check("没有旧文件时记为无", snap["absent"] is True)
        svc.cancel()
        text = (root / "60-forkai-wifi.yaml").read_text(encoding="utf-8")
        check("没有旧文件时留下自动地址", "dhcp4: true" in text and not (root / "wifi-snapshot.json").exists(), text)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        svc = make(root)
        old = "network: {version: 2}\n"
        svc.netplan_path.write_text(old, encoding="utf-8")
        svc.connect("OpenNet", "", "open")
        svc.cancel()
        check("恢复上一份", svc.netplan_path.read_text(encoding="utf-8") == old)


def main() -> int:
    test_signal_and_mask()
    test_scan_and_files()
    test_snapshot()
    fails = [name for name, ok in RESULTS if not ok]
    print(f"[NET] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
          + (f"，失败: {fails}" if fails else "，全部通过 ====="), flush=True)
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
