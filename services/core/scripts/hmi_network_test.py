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
            {"ifname": "lo", "address": "00:00:00:00:00:00"},
            {"ifname": "eth0", "address": "aa:bb:cc:dd:ee:10"},
            {"ifname": "wlan0", "address": "12:34:56:78:9a:bc"},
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
            check("未保存 WiFi 配置不能优先 WiFi", False)
        except NetError as exc:
            check("未保存 WiFi 配置不能优先 WiFi", exc.code == "wifi_not_saved", exc.code)
        svc.save_wifi("Shop", "secret", "wpa", "192.168.1.50", "255.255.255.0", "192.168.1.1", "8.8.8.8")
        mode = (root / "60-forkai-wifi.yaml").stat().st_mode & 0o777
        check("netplan 权限", mode == 0o600, oct(mode))
        manual_state = svc.status("192.168.1.20")
        check(
            "静态模式仍返回实时 IP 与 MAC 字段",
            manual_state["wifi"]["method"] == "manual"
            and manual_state["wifi"]["mac"] == "12:34:56:78:9A:BC"
            and manual_state["wifi"]["interfaces"] == [{"device": "wlan0", "mac": "12:34:56:78:9A:BC"}]
            and manual_state["wifi"]["ip"] == "192.168.1.50"
            and manual_state["wifi"]["liveIp"] == "192.168.1.20"
            and manual_state["wifi"]["connectedSsid"] == "Shop"
            and manual_state["wifi"]["unfinished"] is False,
            str(manual_state["wifi"]),
        )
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
        check("5G 地址只读且返回 MAC", state["fiveg"]["address"] == "192.168.1.20" and state["fiveg"]["mac"] == "AA:BB:CC:DD:EE:10", str(state["fiveg"]))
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


def test_dhcp_save_and_rollback() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        dyn_run_calls = []

        def run_dhcp(argv, timeout=30):
            dyn_run_calls.append(argv)
            if argv[:4] == ["ip", "-4", "-j", "addr"]:
                return 0, json.dumps([
                    {"addr_info": [{"family": "inet", "local": "172.10.25.151", "prefixlen": 22, "dynamic": True}]}
                ]), ""
            if argv[:3] == ["ip", "-4", "route"]:
                return 0, "default via 172.10.24.254 dev wlan0\n", ""
            if argv[0] == "resolvectl":
                return 0, "Link 2 (wlan0): 192.168.0.1\n", ""
            return run(argv, timeout=timeout)

        svc = make(root)
        svc._run = run_dhcp

        # 临时探针连接期间不能设为 WiFi 优先
        svc.connect("Shop", "secret", "wpa")
        probe_state = svc.status("172.10.25.151")
        check("临时探针 unfinished 为真", probe_state["wifi"]["unfinished"] is True)
        try:
            svc.set_priority("wifi")
            check("临时探针未保存不能优先 WiFi", False)
        except NetError as exc:
            check("临时探针未保存不能优先 WiFi", exc.code == "wifi_not_saved", exc.code)

        # 正式保存 DHCP
        lease = svc.save_wifi("Shop", "", "wpa", method="auto")
        text = (root / "60-forkai-wifi.yaml").read_text(encoding="utf-8")
        check(
            "DHCP 正式保存写入 dhcp4 且无静态字段",
            "dhcp4: true" in text and "addresses:" not in text and "gateway4:" not in text,
            text,
        )
        check("DHCP 保存清除 snapshot", not (root / "wifi-snapshot.json").exists())
        check(
            "DHCP 保存返回当前分配 IP 与参数",
            lease["ip"] == "172.10.25.151"
            and lease["netmask"] == "255.255.252.0"
            and lease["gateway"] == "172.10.24.254"
            and lease["dns"] == "192.168.0.1",
            str(lease),
        )
        st = svc.status("172.10.25.151")
        check(
            "DHCP 状态返回 liveIp 与 dynamic 且 unfinished 为假",
            st["wifi"]["method"] == "auto"
            and st["wifi"]["liveIp"] == "172.10.25.151"
            and st["wifi"]["liveNetmask"] == "255.255.252.0"
            and st["wifi"]["liveGateway"] == "172.10.24.254"
            and st["wifi"]["liveDns"] == "192.168.0.1"
            and st["wifi"]["liveDynamic"] is True
            and st["wifi"]["unfinished"] is False
            and st["actual"] == "wifi",
            str(st["wifi"]),
        )

        # DHCP 正式保存后允许设为 WiFi 优先
        svc.set_priority("wifi")
        info = json.loads((root / "params" / "info.json").read_text(encoding="utf-8"))
        check("DHCP 模式允许设 WiFi 优先", info["network"]["use_5G"] is False and info["network"]["wireless_metric"] == 1)

        # DHCP 保存失败（拿不到租约）应回滚旧配置且不残留 snapshot
        old_yaml = (root / "60-forkai-wifi.yaml").read_text(encoding="utf-8")

        def run_no_ip(argv, timeout=30):
            if argv[:4] == ["ip", "-4", "-j", "addr"]:
                return 0, json.dumps([{"addr_info": []}]), ""
            return run(argv, timeout=timeout)

        svc._run = run_no_ip
        failed = False
        try:
            svc.save_wifi("BadNet", "wrongpass", "wpa", method="auto")
        except NetError as exc:
            failed = exc.code == "connect_failed"
        check("DHCP 连接失败报错", failed)
        check(
            "DHCP 失败回滚原 netplan 且清理 snapshot",
            (root / "60-forkai-wifi.yaml").read_text(encoding="utf-8") == old_yaml
            and not (root / "wifi-snapshot.json").exists(),
        )


def test_legacy_wpa_and_ethernet_netplan() -> None:
    """覆盖实车 wpa_supplicant + 01-network-manager-all.yaml（含重复 ethernets/addresses 键）场景。"""
    vehicle_yaml = """# Let NetworkManager manage all devices on this system
network:
 ethernets:
    wlan0:
      dhcp4: no
      dhcp6: no
      addresses: [172.16.10.151/23]
      gateway4: 172.16.10.1
      nameservers:
        addresses: [192.168.0.1,61.177.7.1,8.8.8.8]
 ethernets:
    eth0:
      dhcp4: no
      dhcp6: no
      addresses: [10.8.8.8/24]
      addresses: [10.6.6.6/24]
 version: 2
"""
    vehicle_wpa = """network={
ssid="Junion-office"
psk="Junion2022"
scan_ssid=1
key_mgmt=WPA-PSK
bgscan="simple:5:-75:20"
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        np_dir = root / "netplan"
        np_dir.mkdir(parents=True, exist_ok=True)
        legacy_file = np_dir / "01-network-manager-all.yaml"
        legacy_back = np_dir / "01-network-manager-all.yaml_back"
        conflict_file = np_dir / "60-forkai-wifi.yaml"
        wpa_file = root / "wpa_supplicant.conf"
        legacy_file.write_text(vehicle_yaml, encoding="utf-8")
        legacy_back.write_text(vehicle_yaml, encoding="utf-8")
        # 模拟历史上残留的冲突文件
        conflict_file.write_text(
            "network:\n  version: 2\n  wifis:\n    wlan0:\n      dhcp4: true\n",
            encoding="utf-8",
        )
        wpa_file.write_text(vehicle_wpa, encoding="utf-8")

        calls = []
        current_ip = ["172.16.10.151"]

        def run_vehicle(argv, timeout=30):
            calls.append(argv)
            if argv[:4] == ["ip", "-4", "-j", "addr"]:
                return 0, json.dumps([
                    {"addr_info": [{"family": "inet", "local": current_ip[0], "prefixlen": 23}]}
                ]), ""
            if argv[:3] == ["ip", "-4", "route"]:
                return 0, "default via 172.16.10.1 dev wlan0\n", ""
            if argv[:2] == ["systemctl", "restart"]:
                return 0, "", ""
            if argv == ["netplan", "apply"]:
                return 0, "", ""
            return run(argv, timeout=timeout)

        svc = NetworkService(
            {
                "network": {
                    "jarvisParamsDir": "",
                    "wifiNetplanPath": str(conflict_file),
                    "wpaSupplicantPath": str(wpa_file),
                }
            },
            root,
            run=run_vehicle,
            have=lambda name: name in {"ip", "iw", "netplan", "ping", "resolvectl", "systemctl"},
            is_wireless=lambda name: name == "wlan0",
            sleep=lambda _seconds: None,
        )

        # 1. 状态读取：能读到原厂 01-network-manager-all.yaml + wpa_supplicant.conf
        st = svc.status("172.10.25.151")
        check(
            "实车模式正确读取已存 SSID/hasPassword/静态 IP/网关/DNS",
            st["wifi"]["method"] == "manual"
            and st["wifi"]["ssid"] == "Junion-office"
            and st["wifi"]["hasPassword"] is True
            and st["wifi"]["ip"] == "172.16.10.151"
            and st["wifi"]["netmask"] == "255.255.254.0"
            and st["wifi"]["gateway"] == "172.16.10.1"
            and st["wifi"]["dns"] == "192.168.0.1",
            str(st["wifi"]),
        )
        check(
            "live_network_summary 返回当前无线网卡实时 IP",
            svc.live_network_summary() == {"ip": "172.16.10.151", "interface": "wlan0"},
            str(svc.live_network_summary()),
        )

        # 2. 只修改 IP 和网关，密码和 DNS 均留空：不重配 wpa_supplicant、清理残留冲突文件、保留 eth0 双地址、同步 _back
        calls.clear()
        current_ip[0] = "172.16.10.188"
        res = svc.save_wifi(
            "Junion-office",
            "",
            "wpa",
            ip="172.16.10.188",
            netmask="255.255.254.0",
            gateway="172.16.10.254",
            dns="",
            method="manual",
        )
        updated_text = legacy_file.read_text(encoding="utf-8")
        check(
            "只改 IP/网关返回新参数并沿用原有 DNS",
            res["ip"] == "172.16.10.188"
            and res["gateway"] == "172.16.10.254"
            and res["dns"] == "192.168.0.1",
            str(res),
        )
        check("清理残留冲突的 60-forkai-wifi.yaml", not conflict_file.exists())
        check(
            "保留 eth0 两个地址且 wlan0 更新到新 IP 与网关",
            "10.8.8.8/24" in updated_text
            and "10.6.6.6/24" in updated_text
            and "172.16.10.188/23" in updated_text
            and "172.16.10.254" in updated_text
            and "61.177.7.1" in updated_text
            and "wifis:" not in updated_text,
            updated_text,
        )
        check("同步更新 01-network-manager-all.yaml_back", legacy_back.read_text(encoding="utf-8") == updated_text)
        check(
            "仅改 IP/网关时不重启 wpa_supplicant",
            not any(c[:2] == ["systemctl", "restart"] for c in calls),
            str(calls),
        )

        # 3. 修改 SSID 与密码：更新 wpa_supplicant.conf（保留 bgscan）并重启 wpa_supplicant
        calls.clear()
        svc.save_wifi(
            "NewOffice",
            "NewPass123",
            "wpa",
            ip="172.16.10.189",
            netmask="255.255.254.0",
            gateway="172.16.10.254",
            dns="114.114.114.114",
            method="manual",
        )
        new_wpa_text = wpa_file.read_text(encoding="utf-8")
        check(
            "切换热点时更新 wpa_supplicant.conf 并保留 bgscan",
            'ssid="NewOffice"' in new_wpa_text
            and 'psk="NewPass123"' in new_wpa_text
            and 'bgscan="simple:5:-75:20"' in new_wpa_text,
            new_wpa_text,
        )
        check(
            "切换热点时重启 wpa_supplicant",
            ["systemctl", "restart", "wpa_supplicant"] in calls,
            str(calls),
        )

        # 4. 静态保存若 netplan apply 失败：必须完整回滚 netplan 和 wpa_supplicant.conf 并附带 detail
        before_yaml = legacy_file.read_text(encoding="utf-8")
        before_wpa = wpa_file.read_text(encoding="utf-8")
        fail_once = [True]

        def run_apply_fail(argv, timeout=30):
            if argv == ["netplan", "apply"] and fail_once[0]:
                fail_once[0] = False
                return 1, "", "Error in network definition: simulated error"
            return run_vehicle(argv, timeout=timeout)

        svc._run = run_apply_fail
        got_err = None
        try:
            svc.save_wifi(
                "BrokenNet",
                "BrokenPass",
                "wpa",
                ip="172.16.10.199",
                netmask="255.255.254.0",
                gateway="172.16.10.1",
                dns="8.8.8.8",
                method="manual",
            )
        except NetError as exc:
            got_err = exc
        check(
            "静态保存失败返回 command_failed 及 detail",
            got_err is not None and got_err.code == "command_failed" and "simulated error" in got_err.detail,
            str(got_err),
        )
        check(
            "静态保存失败回滚 netplan 与 wpa_supplicant 并清理 snapshot",
            legacy_file.read_text(encoding="utf-8") == before_yaml
            and wpa_file.read_text(encoding="utf-8") == before_wpa
            and not (root / "wifi-snapshot.json").exists(),
        )


def main() -> int:
    test_signal_and_mask()
    test_scan_and_files()
    test_snapshot()
    test_dhcp_save_and_rollback()
    test_legacy_wpa_and_ethernet_netplan()
    fails = [name for name, ok in RESULTS if not ok]
    print(f"[NET] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
          + (f"，失败: {fails}" if fails else "，全部通过 ====="), flush=True)
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
