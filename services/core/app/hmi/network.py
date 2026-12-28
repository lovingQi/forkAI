"""车载屏网络设置。

Ubuntu 服务器版不启用 NetworkManager。无线扫描用 iw，支持两种无线配置形态：
1. 独立 netplan 无线文件（默认 /etc/netplan/60-forkai-wifi.yaml，使用 wifis 段）。
2. 车端既有 wpa_supplicant + ethernets netplan 形态（例如 /etc/netplan/01-network-manager-all.yaml
   中已将无线网卡定义在 ethernets 下，由独立 wpa_supplicant.service 读取 /etc/wpa_supplicant/wpa_supplicant.conf）：
   自动原地更新该 netplan 文件中的无线网卡 IP/掩码/网关/DNS（保留 eth0 等其他网卡与重复键），
   仅在 SSID/密码/加密方式变化时更新 wpa_supplicant.conf 并重载服务，避免设备类型冲突。

Jarvis 参数只改 info.json 的 network 与 service.json 的 robot_ip，进程重启后才重新读取。
"""
import copy
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

_PREFERRED_METRIC = 1
_OTHER_METRIC = 1000
_IFACE_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,15}$")
_MAC_RE = re.compile(r"^[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}$")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_CONNECT_POLLS = 20


class NetError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = str(detail or "").strip()


def signal_bars(percent: int) -> int:
    """与 Jarvis 用质量百分比分档的算法一致，结果限制在 0–4。"""
    value = max(0, min(100, int(percent))) / 100
    bars = int((value + 0.2499999) / 0.25)
    return max(0, min(4, bars))


def dbm_to_percent(dbm: float) -> int:
    if dbm <= -100:
        return 0
    if dbm >= -50:
        return 100
    return int(2 * (dbm + 100))


def netmask_prefix(mask: str) -> int:
    try:
        number = int(ipaddress.IPv4Address(mask))
    except ipaddress.AddressValueError as exc:
        raise NetError("invalid_params") from exc
    bits = f"{number:032b}"
    if "01" in bits:
        raise NetError("invalid_params")
    return bits.count("1")


def prefix_to_netmask(prefix: int) -> str:
    return str(ipaddress.IPv4Network(f"0.0.0.0/{prefix}").netmask)


def _ipv4(text: str) -> str:
    try:
        return str(ipaddress.IPv4Address(str(text or "").strip()))
    except ipaddress.AddressValueError as exc:
        raise NetError("invalid_params") from exc


def _default_run(argv: list, timeout: int = 30) -> tuple:
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NetError("command_failed") from exc
    return proc.returncode, proc.stdout or "", proc.stderr or ""


class NetworkService:
    def __init__(self, cfg: dict, data_root: Path, run=None, have=None, is_wireless=None, sleep=None):
        net = cfg.get("network") or {}
        params = str(net.get("jarvisParamsDir") or "").strip()
        self.params_dir = Path(params) if params else None
        configured = str(net.get("wifiNetplanPath") or "/etc/netplan/60-forkai-wifi.yaml")
        self.netplan_path = Path(configured)
        wpa_path = str(net.get("wpaSupplicantPath") or "/etc/wpa_supplicant/wpa_supplicant.conf")
        self.wpa_supplicant_path = Path(wpa_path)
        self.data_root = Path(data_root)
        self.snapshot_path = self.data_root / "wifi-snapshot.json"
        self._run = run or _default_run
        self._have = have or shutil.which
        self._is_wireless = is_wireless or _sysfs_wireless
        self._sleep = sleep or time.sleep
        self.running_robot_ip = self._read_robot_ip()

    def live_network_summary(self) -> dict:
        """返回本机当前生效的对外 IP（优先无线网卡，次选已配置的 5G 网卡），供本机/车辆信息实时展示。"""
        links = self._links()
        wifi_ifaces = [item["device"] for item in links if item["device"] != "lo" and self._is_wireless(item["device"])]
        chosen = _chosen_wifi(wifi_ifaces, self._saved_network_interface())
        if chosen:
            live_ip, _prefix = self._live_addr(chosen)
            if live_ip:
                return {"ip": live_ip, "interface": chosen}
        saved_fiveg = self._saved_fiveg_interface()
        if saved_fiveg:
            live_ip, _prefix = self._live_addr(saved_fiveg)
            if live_ip:
                return {"ip": live_ip, "interface": saved_fiveg}
        return {"ip": "", "interface": chosen or saved_fiveg or ""}

    def restore_on_startup(self) -> None:
        snap = self._read_snapshot()
        if snap is None:
            return
        if snap.get("absent") and snap.get("mode") != "legacy" and not snap.get("extraPath"):
            self._remove_snapshot()
            return
        self._restore_from_snapshot(snap, apply_changes=True, delete_when_absent=False)
        self._remove_snapshot()

    def status(self, state_ip: str) -> dict:
        links = self._links()
        mac_by_iface = {item["device"]: item["mac"] for item in links}
        wifi_ifaces = [item["device"] for item in links if item["device"] != "lo" and self._is_wireless(item["device"])]
        saved_wifi = self._saved_network_interface()
        chosen = _chosen_wifi(wifi_ifaces, saved_wifi)
        fiveg_ifaces = self._fiveg_ifaces(links)
        saved_fiveg = self._saved_fiveg_interface()
        selected_fiveg = saved_fiveg if any(item["device"] == saved_fiveg for item in fiveg_ifaces) else ""
        wifi_cfg = self._wifi_form(chosen)
        preferred = self._preferred()
        actual = self._actual(str(state_ip or "").strip(), wifi_cfg.get("liveIp") or "")
        restart = bool(preferred) and actual != preferred
        return {
            "scanAvailable": bool(self._have("iw")),
            "netplanAvailable": bool(self._have("netplan")),
            "jarvisParamsConfigured": self._params_ready(),
            "preferred": preferred,
            "actual": actual,
            "restartRequired": restart,
            "wifi": {
                "interface": chosen,
                "mac": mac_by_iface.get(chosen, "") if chosen else "",
                "interfaces": [{"device": name, "mac": mac_by_iface.get(name, "")} for name in wifi_ifaces],
                "needPick": len(wifi_ifaces) != 1 and chosen is None,
                "ssid": wifi_cfg.get("ssid") or "",
                "connectedSsid": wifi_cfg.get("connectedSsid") or "",
                "hasPassword": bool(wifi_cfg.get("hasPassword")),
                "method": wifi_cfg.get("method"),
                "ip": wifi_cfg.get("ip") or "",
                "netmask": wifi_cfg.get("netmask") or "",
                "gateway": wifi_cfg.get("gateway") or "",
                "dns": wifi_cfg.get("dns") or "",
                "liveIp": wifi_cfg.get("liveIp") or "",
                "liveNetmask": wifi_cfg.get("liveNetmask") or "",
                "liveGateway": wifi_cfg.get("liveGateway") or "",
                "liveDns": wifi_cfg.get("liveDns") or "",
                "liveDynamic": bool(wifi_cfg.get("liveDynamic")),
                "unfinished": self._read_snapshot() is not None,
            },
            "fiveg": {
                "interface": selected_fiveg,
                "mac": mac_by_iface.get(selected_fiveg, "") if selected_fiveg else "",
                "interfaces": fiveg_ifaces,
                "address": _address_of(fiveg_ifaces, selected_fiveg),
                "robotIp": self._read_robot_ip(),
            },
        }

    def scan(self) -> dict:
        if not self._have("iw"):
            raise NetError("iw_missing")
        iface = self._iface_for_wifi_action()
        up_code, _up_out, _up_err = self._run(["ip", "link", "set", "dev", iface, "up"], timeout=10)
        if up_code != 0:
            raise NetError("command_failed")
        code, out, _err = self._run(["iw", "dev", iface, "scan"], timeout=20)
        if code != 0:
            raise NetError("command_failed")
        link_ssid = ""
        link_code, link_out, _link_err = self._run(["iw", "dev", iface, "link"], timeout=10)
        if link_code == 0:
            link_ssid = _link_ssid(link_out)
        return {"hotspots": _collapse_hotspots(_parse_scan(out), link_ssid)}

    def set_wifi_interface(self, name: str) -> None:
        iface = _check_iface(name)
        if iface not in self._wifi_ifaces():
            raise NetError("wifi_nic_invalid")
        self._update_network(lambda section: section.__setitem__("network_interface", iface))

    def connect(self, ssid: str, password: str, security: str) -> dict:
        self._require_netplan()
        iface = self._iface_for_wifi_action()
        ssid = _check_ssid(ssid)
        secret = self._password_for(ssid, password, security, iface=iface)
        legacy_path = self._legacy_netplan_path(iface)
        self._ensure_snapshot(iface, legacy_path=legacy_path)
        wpa_changed = False
        try:
            wpa_changed = self._write_wifi_config(
                iface,
                ssid,
                secret,
                security,
                dhcp=True,
                address="",
                gateway="",
                dns_list=[],
                legacy_path=legacy_path,
            )
            if wpa_changed:
                self._reload_wpa_supplicant(iface)
            self._apply()
            lease = self._wait_lease(iface)
        except NetError:
            self._restore_snapshot(reload_wpa=wpa_changed)
            raise
        if not lease:
            self._restore_snapshot(reload_wpa=wpa_changed)
            raise NetError("connect_failed")
        self._remember_wifi_iface(iface)
        return lease

    def cancel(self) -> None:
        snap = self._read_snapshot()
        if snap is None:
            return
        if snap.get("absent") and snap.get("mode") != "legacy" and not snap.get("extraPath"):
            self._remove_snapshot()
            return
        self._restore_from_snapshot(snap, apply_changes=True, delete_when_absent=False)
        self._remove_snapshot()

    def save_wifi(
        self,
        ssid: str,
        password: str,
        security: str,
        ip: str = "",
        netmask: str = "",
        gateway: str = "",
        dns: str = "",
        method: str = "manual",
    ) -> dict:
        self._require_netplan()
        iface = self._iface_for_wifi_action()
        ssid = _check_ssid(ssid)
        secret = self._password_for(ssid, password, security, iface=iface)
        mode = str(method or "manual").strip().lower()
        legacy_path = self._legacy_netplan_path(iface)
        if mode == "auto":
            prev_ip, _prev_prefix, prev_dynamic = self._live_addr_info(iface)
            had_snapshot = self.snapshot_path.is_file()
            self._ensure_snapshot(iface, legacy_path=legacy_path)
            wpa_changed = False
            try:
                wpa_changed = self._write_wifi_config(
                    iface,
                    ssid,
                    secret,
                    security,
                    dhcp=True,
                    address="",
                    gateway="",
                    dns_list=[],
                    legacy_path=legacy_path,
                )
                if wpa_changed:
                    self._reload_wpa_supplicant(iface)
                self._apply()
                lease = self._wait_lease(
                    iface,
                    wait_for_change_from=prev_ip if (prev_ip and not prev_dynamic) else "",
                )
            except NetError:
                self._rollback_failed_save(had_snapshot, reload_wpa=wpa_changed)
                raise
            if not lease:
                self._rollback_failed_save(had_snapshot, reload_wpa=wpa_changed)
                raise NetError("connect_failed")
            if legacy_path is not None:
                self._sync_legacy_backup(legacy_path)
            self._remember_wifi_iface(iface)
            self._remove_snapshot()
            return lease
        if mode != "manual":
            raise NetError("invalid_params")
        prefix = netmask_prefix(netmask)
        ip_clean = _ipv4(ip)
        address = f"{ip_clean}/{prefix}"
        gateway_clean = _ipv4(gateway)
        dns_list = self._resolve_dns_list(dns, iface)
        had_snapshot = self.snapshot_path.is_file()
        self._ensure_snapshot(iface, legacy_path=legacy_path)
        wpa_changed = False
        try:
            wpa_changed = self._write_wifi_config(
                iface,
                ssid,
                secret,
                security,
                dhcp=False,
                address=address,
                gateway=gateway_clean,
                dns_list=dns_list,
                legacy_path=legacy_path,
            )
            if wpa_changed:
                self._reload_wpa_supplicant(iface)
            self._apply()
        except NetError:
            self._rollback_failed_save(had_snapshot, reload_wpa=wpa_changed)
            raise
        if legacy_path is not None:
            self._sync_legacy_backup(legacy_path)
        self._wait_static_ip(iface, ip_clean)
        self._remember_wifi_iface(iface)
        self._remove_snapshot()
        return {
            "ip": ip_clean,
            "netmask": prefix_to_netmask(prefix),
            "gateway": gateway_clean,
            "dns": dns_list[0] if dns_list else "",
        }

    def set_fiveg_interface(self, name: str) -> None:
        iface = _check_iface(name)
        if iface not in {item["device"] for item in self._fiveg_ifaces()}:
            raise NetError("invalid_params")
        self._update_network(lambda section: section.__setitem__("5G_interface", iface))

    def set_fiveg_address(self, ip: str) -> None:
        robot_ip = _ipv4(ip)
        self._update_service(lambda data: data.__setitem__("robot_ip", robot_ip))

    def set_priority(self, mode: str) -> None:
        if mode == "wifi":
            if not self._wifi_saved():
                raise NetError("wifi_not_saved")
            values = {"use_5G": False, "wireless_metric": _PREFERRED_METRIC, "5G_metric": _OTHER_METRIC}
        elif mode == "5g":
            if not self._fiveg_ready():
                raise NetError("fiveg_incomplete")
            values = {"use_5G": True, "5G_metric": _PREFERRED_METRIC, "wireless_metric": _OTHER_METRIC}
        else:
            raise NetError("invalid_params")

        def apply(section: dict) -> None:
            section.update(values)

        self._update_network(apply)

    def ping(self, iface: str, host: str) -> dict:
        name = _check_iface(iface)
        allowed = set(self._wifi_ifaces())
        allowed.update(item["device"] for item in self._fiveg_ifaces())
        chosen = _chosen_wifi(self._wifi_ifaces(), self._saved_network_interface())
        if chosen:
            allowed.add(chosen)
        if name not in allowed:
            raise NetError("invalid_params")
        target = _ipv4(host)
        if not self._have("ping"):
            raise NetError("command_failed")
        _code, out, _err = self._run(["ping", "-I", name, "-c", "3", "-W", "1", target], timeout=8)
        received = _ping_received(out)
        return {"succeed": True, "transmitted": 3, "received": received, "ok": received > 0}

    def _iface_for_wifi_action(self) -> str:
        ifaces = self._wifi_ifaces()
        chosen = _chosen_wifi(ifaces, self._saved_network_interface())
        if chosen:
            return chosen
        if not ifaces:
            raise NetError("no_wifi_device")
        raise NetError("wifi_nic_required")

    def _remember_wifi_iface(self, iface: str) -> None:
        if not self._params_ready():
            return
        self._update_network(lambda section: section.__setitem__("network_interface", iface))

    def _password_for(self, ssid: str, password: str, security: str, iface: str | None = None) -> str:
        if security == "open":
            return ""
        if security != "wpa":
            raise NetError("invalid_params")
        text = str(password or "")
        if "\n" in text or "\r" in text or "\x00" in text:
            raise NetError("invalid_params")
        if text:
            return text
        current = self._load_wifi_config(iface)
        if current and current.get("ssid") == ssid and current.get("password"):
            return str(current["password"])
        raise NetError("invalid_params")

    def _resolve_dns_list(self, dns: str, iface: str | None) -> list:
        raw = str(dns or "").strip()
        if raw:
            parts = [item.strip() for item in re.split(r"[\s,]+", raw) if item.strip()]
            return [_ipv4(item) for item in parts]
        saved = self._load_wifi_config(iface)
        if saved and saved.get("dnsList"):
            valid = []
            for item in saved["dnsList"]:
                try:
                    valid.append(_ipv4(item))
                except NetError:
                    continue
            if valid:
                return valid
        live_dns = self._live_dns(iface)
        if live_dns:
            try:
                return [_ipv4(live_dns)]
            except NetError:
                pass
        return []

    def _wait_static_ip(self, iface: str, expected_ip: str) -> None:
        for _ in range(3):
            ip, _prefix, _dynamic = self._live_addr_info(iface)
            if ip == expected_ip:
                return
            self._sleep(0.5)

    def _wait_lease(self, iface: str, wait_for_change_from: str = "") -> dict:
        stale_grace = 3
        for idx in range(_CONNECT_POLLS):
            ip, prefix, is_dynamic = self._live_addr_info(iface)
            if ip:
                if wait_for_change_from and ip == wait_for_change_from and not is_dynamic and idx < stale_grace:
                    self._sleep(1)
                    continue
                gateway = self._live_gateway(iface)
                dns = self._live_dns(iface)
                mask = prefix_to_netmask(prefix) if prefix is not None else ""
                return {"ip": ip, "netmask": mask, "gateway": gateway, "dns": dns}
            self._sleep(1)
        return {}

    def _wifi_form(self, iface: str | None) -> dict:
        saved = self._load_wifi_config(iface)
        live_ip, prefix, live_dynamic = self._live_addr_info(iface) if iface else ("", None, False)
        live_netmask = prefix_to_netmask(prefix) if (live_ip and prefix is not None) else ""
        live_gateway = self._live_gateway(iface) if live_ip else ""
        live_dns = self._live_dns(iface) if live_ip else ""
        link_ssid = ""
        if iface and self._have("iw"):
            code, out, _err = self._run(["iw", "dev", iface, "link"], timeout=10)
            if code == 0:
                link_ssid = _link_ssid(out)
        form = {
            "ssid": link_ssid,
            "connectedSsid": link_ssid,
            "hasPassword": False,
            "method": None,
            "ip": live_ip,
            "netmask": live_netmask,
            "gateway": live_gateway,
            "dns": live_dns,
            "liveIp": live_ip,
            "liveNetmask": live_netmask,
            "liveGateway": live_gateway,
            "liveDns": live_dns,
            "liveDynamic": live_dynamic,
        }
        if saved and saved.get("iface") == iface:
            form["ssid"] = saved.get("ssid") or link_ssid
            form["hasPassword"] = bool(saved.get("password"))
            form["method"] = "auto" if saved.get("dhcp") else "manual"
            if form["method"] == "manual":
                form["ip"] = saved.get("ip") or ""
                form["netmask"] = saved.get("netmask") or ""
                form["gateway"] = saved.get("gateway") or ""
                form["dns"] = saved.get("dns") or ""
        return form

    def _live_addr_info(self, iface: str | None) -> tuple:
        if not iface or not self._have("ip"):
            return "", None, False
        code, out, _err = self._run(["ip", "-4", "-j", "addr", "show", "dev", iface], timeout=10)
        if code != 0 or not out.strip():
            return "", None, False
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            return "", None, False
        for item in data if isinstance(data, list) else []:
            for info in item.get("addr_info") or []:
                if info.get("family") == "inet" and info.get("local"):
                    prefix = info.get("prefixlen")
                    return (
                        str(info["local"]),
                        int(prefix) if prefix is not None else None,
                        bool(info.get("dynamic")),
                    )
        return "", None, False

    def _live_addr(self, iface: str | None) -> tuple:
        ip, prefix, _dynamic = self._live_addr_info(iface)
        return ip, prefix

    def _live_gateway(self, iface: str | None) -> str:
        if not iface or not self._have("ip"):
            return ""
        code, out, _err = self._run(["ip", "-4", "route", "show", "dev", iface], timeout=10)
        if code != 0:
            return ""
        match = re.search(r"default via (\d+\.\d+\.\d+\.\d+)", out)
        return match.group(1) if match else ""

    def _live_dns(self, iface: str | None) -> str:
        if iface and self._have("resolvectl"):
            code, out, _err = self._run(["resolvectl", "dns", iface], timeout=10)
            if code == 0:
                match = re.search(r"(\d+\.\d+\.\d+\.\d+)", out)
                if match:
                    return match.group(1)
        try:
            text = Path("/etc/resolv.conf").read_text(encoding="utf-8")
        except OSError:
            return ""
        match = re.search(r"^nameserver\s+(\d+\.\d+\.\d+\.\d+)", text, re.M)
        return match.group(1) if match else ""

    def _wifi_ifaces(self) -> list:
        names = []
        for item in self._links():
            name = item["device"]
            if name != "lo" and self._is_wireless(name):
                names.append(name)
        return names

    def _fiveg_ifaces(self, links: list | None = None) -> list:
        items = []
        for entry in (links if links is not None else self._links()):
            name = entry["device"]
            if name == "lo" or self._is_wireless(name):
                continue
            ip, _prefix = self._live_addr(name)
            items.append({"device": name, "address": ip, "mac": entry["mac"]})
        return items

    def _links(self) -> list:
        if not self._have("ip"):
            return []
        code, out, _err = self._run(["ip", "-j", "link", "show"], timeout=10)
        if code != 0 or not out.strip():
            return []
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            return []
        items = []
        for item in data if isinstance(data, list) else []:
            name = str(item.get("ifname") or "")
            if not name:
                continue
            mac = _normalize_mac(str(item.get("address") or ""))
            if not mac and self._run is _default_run:
                mac = _sysfs_mac(name)
            items.append({"device": name, "mac": mac})
        return items

    def _link_names(self) -> list:
        return [item["device"] for item in self._links()]

    def _preferred(self):
        section = self._network_section()
        if section is None:
            return None
        use_5g = section.get("use_5G")
        try:
            wifi_metric = int(section.get("wireless_metric"))
            fiveg_metric = int(section.get("5G_metric"))
        except (TypeError, ValueError):
            return None
        if use_5g is True and fiveg_metric < wifi_metric:
            return "5g"
        if use_5g is False and wifi_metric < fiveg_metric:
            return "wifi"
        return None

    def _actual(self, state_ip: str, wifi_ip: str) -> str:
        robot_ip = self.running_robot_ip
        if wifi_ip and robot_ip and wifi_ip == robot_ip:
            return "unknown"
        if not state_ip:
            return "unknown"
        if wifi_ip and state_ip == wifi_ip:
            return "wifi"
        if robot_ip and state_ip == robot_ip:
            return "5g"
        return "unknown"

    def _wifi_saved(self) -> bool:
        if self._read_snapshot() is not None:
            return False
        chosen = _chosen_wifi(self._wifi_ifaces(), self._saved_network_interface())
        saved = self._load_wifi_config(chosen)
        if not saved or not saved.get("ssid"):
            return False
        if saved.get("dhcp"):
            return True
        return bool(saved.get("ip"))

    def _fiveg_ready(self) -> bool:
        section = self._network_section() or {}
        iface = str(section.get("5G_interface") or "").strip()
        robot_ip = self._read_robot_ip()
        if not iface or not robot_ip:
            return False
        try:
            _ipv4(robot_ip)
        except NetError:
            return False
        return True

    def _saved_network_interface(self) -> str:
        section = self._network_section() or {}
        return str(section.get("network_interface") or "").strip()

    def _saved_fiveg_interface(self) -> str:
        section = self._network_section() or {}
        return str(section.get("5G_interface") or "").strip()

    def _network_section(self):
        path = self._info_path()
        if path is None or not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        section = data.get("network") if isinstance(data, dict) else None
        return section if isinstance(section, dict) else None

    def _read_robot_ip(self) -> str:
        path = self._service_path()
        if path is None or not path.is_file():
            return ""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return ""
        if not isinstance(data, dict):
            return ""
        return str(data.get("robot_ip") or "").strip()

    def _params_ready(self) -> bool:
        return self.params_dir is not None and self.params_dir.is_dir()

    def _info_path(self):
        if not self._params_ready():
            return None
        return self.params_dir / "info.json"

    def _service_path(self):
        if not self._params_ready():
            return None
        return self.params_dir / "service.json"

    def _update_network(self, mutate) -> None:
        path = self._info_path()
        if path is None:
            raise NetError("jarvis_params_unconfigured")

        def change(data: dict) -> None:
            section = data.get("network")
            if not isinstance(section, dict):
                section = {}
                data["network"] = section
            mutate(section)

        _update_json(path, change)

    def _update_service(self, mutate) -> None:
        path = self._service_path()
        if path is None:
            raise NetError("jarvis_params_unconfigured")
        _update_json(path, mutate)

    def _require_netplan(self) -> None:
        if not self._have("netplan"):
            raise NetError("netplan_missing")

    def _apply(self) -> None:
        code, out, err = self._run(["netplan", "apply"], timeout=40)
        if code != 0:
            detail = _summarize_cmd_error(out, err)
            print(f"[forkai-core] netplan apply 失败 (code={code}): {detail}", file=sys.stderr, flush=True)
            raise NetError("command_failed", detail=detail)

    def _reload_wpa_supplicant(self, iface: str) -> None:
        if self._have("systemctl"):
            code, out, err = self._run(["systemctl", "restart", "wpa_supplicant"], timeout=20)
            if code == 0:
                return
            detail = _summarize_cmd_error(out, err)
            print(f"[forkai-core] systemctl restart wpa_supplicant 失败 (code={code}): {detail}", file=sys.stderr, flush=True)
            raise NetError("command_failed", detail=detail)
        if self._have("wpa_cli"):
            code, out, err = self._run(["wpa_cli", "-i", iface, "reconfigure"], timeout=10)
            if code == 0:
                return
            detail = _summarize_cmd_error(out, err)
            raise NetError("command_failed", detail=detail)

    def _legacy_netplan_path(self, iface: str | None) -> Path | None:
        if not iface:
            return None
        parent = self.netplan_path.parent
        if not parent.is_dir():
            return None
        try:
            candidates = sorted(
                p for p in parent.iterdir()
                if p.is_file() and p.suffix in {".yaml", ".yml"} and p.resolve() != self.netplan_path.resolve()
            )
        except OSError:
            return None
        for path in candidates:
            try:
                data = _load_netplan_yaml_merged(path.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError):
                continue
            eths = ((data.get("network") or {}).get("ethernets") or {}) if isinstance(data, dict) else {}
            if isinstance(eths, dict) and iface in eths:
                return path
        return None

    def _load_wifi_config(self, iface: str | None):
        legacy_path = self._legacy_netplan_path(iface)
        if legacy_path is not None and iface:
            return self._load_legacy_wifi(legacy_path, iface)
        return self._load_netplan()

    def _load_legacy_wifi(self, path: Path, iface: str):
        try:
            data = _load_netplan_yaml_merged(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            return None
        eths = ((data.get("network") or {}).get("ethernets") or {}) if isinstance(data, dict) else {}
        spec = eths.get(iface) if isinstance(eths, dict) else None
        if not isinstance(spec, dict):
            return None
        wpa = self._load_wpa_supplicant()
        address, prefix = _parse_first_cidr(spec.get("addresses") or [])
        gateway = _extract_gateway(spec)
        dns_list = _extract_dns_list(spec)
        return {
            "iface": str(iface),
            "ssid": str((wpa or {}).get("ssid") or ""),
            "password": str((wpa or {}).get("password") or ""),
            "dhcp": bool(spec.get("dhcp4")),
            "ip": address,
            "netmask": prefix_to_netmask(prefix) if prefix is not None else "",
            "gateway": gateway,
            "dns": str(dns_list[0]) if dns_list else "",
            "dnsList": dns_list,
        }

    def _load_wpa_supplicant(self):
        if not self.wpa_supplicant_path.is_file():
            return None
        try:
            text = self.wpa_supplicant_path.read_text(encoding="utf-8")
        except OSError:
            return None
        return _parse_wpa_supplicant(text)

    def _load_netplan(self):
        if not self.netplan_path.is_file():
            return None
        try:
            data = _load_netplan_yaml_merged(self.netplan_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            return None
        wifis = ((data.get("network") or {}).get("wifis") or {}) if isinstance(data, dict) else {}
        if not isinstance(wifis, dict) or not wifis:
            return None
        iface, spec = next(iter(wifis.items()))
        if not isinstance(spec, dict):
            return None
        points = spec.get("access-points") or {}
        ssid = ""
        password = ""
        if isinstance(points, dict) and points:
            ssid, point = next(iter(points.items()))
            if isinstance(point, dict):
                password = str(point.get("password") or "")
        address, prefix = _parse_first_cidr(spec.get("addresses") or [])
        gateway = _extract_gateway(spec)
        dns_list = _extract_dns_list(spec)
        return {
            "iface": str(iface),
            "ssid": str(ssid),
            "password": password,
            "dhcp": bool(spec.get("dhcp4")),
            "ip": address,
            "netmask": prefix_to_netmask(prefix) if prefix is not None else "",
            "gateway": gateway,
            "dns": str(dns_list[0]) if dns_list else "",
            "dnsList": dns_list,
        }

    def _write_wifi_config(
        self,
        iface: str,
        ssid: str,
        password: str,
        security: str,
        dhcp: bool,
        address: str,
        gateway: str,
        dns_list: list,
        legacy_path: Path | None = None,
    ) -> bool:
        if legacy_path is None:
            self._write_wifi_yaml(iface, ssid, password, dhcp=dhcp, address=address, gateway=gateway, dns_list=dns_list)
            return False
        # 清理历史上可能残留的同网卡 wifis 文件，防止 netplan 报 changes device type 冲突
        if self._netplan_contains_iface(self.netplan_path, iface):
            try:
                self.netplan_path.unlink()
            except FileNotFoundError:
                pass
        wpa_changed = self._write_wpa_if_needed(ssid, password, security)
        self._write_legacy_ethernet_yaml(legacy_path, iface, dhcp=dhcp, address=address, gateway=gateway, dns_list=dns_list)
        return wpa_changed

    def _netplan_contains_iface(self, path: Path, iface: str) -> bool:
        if not path.is_file():
            return False
        try:
            data = _load_netplan_yaml_merged(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            return False
        net = data.get("network") if isinstance(data, dict) else None
        if not isinstance(net, dict):
            return False
        for section_name in ("wifis", "ethernets"):
            sec = net.get(section_name)
            if isinstance(sec, dict) and iface in sec:
                return True
        return False

    def _write_wpa_if_needed(self, ssid: str, password: str, security: str) -> bool:
        old_text = ""
        if self.wpa_supplicant_path.is_file():
            try:
                old_text = self.wpa_supplicant_path.read_text(encoding="utf-8")
            except OSError:
                old_text = ""
        current = _parse_wpa_supplicant(old_text) if old_text else None
        if (
            current is not None
            and current.get("ssid") == ssid
            and current.get("security") == security
            and (security == "open" or current.get("password") == password)
        ):
            return False
        new_text = _render_wpa_supplicant(old_text, ssid, password, security)
        _atomic_text(self.wpa_supplicant_path, new_text, mode=0o600)
        return True

    def _write_legacy_ethernet_yaml(
        self,
        path: Path,
        iface: str,
        dhcp: bool,
        address: str,
        gateway: str,
        dns_list: list,
    ) -> None:
        try:
            raw_text = path.read_text(encoding="utf-8") if path.is_file() else ""
            data = _load_netplan_yaml_merged(raw_text) if raw_text.strip() else {}
        except (OSError, yaml.YAMLError) as exc:
            raise NetError("command_failed", detail=f"解析 {path.name} 失败: {exc}") from exc
        if not isinstance(data, dict):
            data = {}
        net = data.get("network")
        if not isinstance(net, dict):
            net = {}
            data["network"] = net
        net.setdefault("version", 2)
        eths = net.get("ethernets")
        if not isinstance(eths, dict):
            eths = {}
            net["ethernets"] = eths
        old_spec = eths.get(iface) if isinstance(eths.get(iface), dict) else {}
        spec = copy.deepcopy(old_spec)
        spec["dhcp4"] = bool(dhcp)
        spec.setdefault("dhcp6", False)
        if dhcp:
            spec.pop("addresses", None)
            spec.pop("gateway4", None)
            spec.pop("nameservers", None)
            if isinstance(spec.get("routes"), list):
                kept = [r for r in spec["routes"] if not (isinstance(r, dict) and str(r.get("to") or "") in {"default", "0.0.0.0/0"})]
                if kept:
                    spec["routes"] = kept
                else:
                    spec.pop("routes", None)
        else:
            spec["addresses"] = [address]
            spec["gateway4"] = gateway
            if isinstance(spec.get("routes"), list):
                kept = [r for r in spec["routes"] if not (isinstance(r, dict) and str(r.get("to") or "") in {"default", "0.0.0.0/0"})]
                if kept:
                    spec["routes"] = kept
                else:
                    spec.pop("routes", None)
            if dns_list:
                spec["nameservers"] = {"addresses": list(dns_list)}
            else:
                spec.pop("nameservers", None)
        eths[iface] = spec
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
        self._write_netplan_text(text, path=path)

    def _sync_legacy_backup(self, legacy_path: Path) -> None:
        backup_path = legacy_path.with_name(legacy_path.name + "_back")
        if not backup_path.is_file():
            return
        try:
            content = legacy_path.read_text(encoding="utf-8")
            _atomic_text(backup_path, content, mode=0o644)
        except OSError:
            return

    def _write_wifi_yaml(self, iface: str, ssid: str, password: str, dhcp: bool, address: str, gateway: str, dns_list: list) -> None:
        point = {"password": password} if password else {}
        spec = {"dhcp4": dhcp, "access-points": {ssid: point}}
        if not dhcp:
            spec["addresses"] = [address]
            spec["gateway4"] = gateway
            if dns_list:
                spec["nameservers"] = {"addresses": list(dns_list)}
        text = yaml.safe_dump(
            {"network": {"version": 2, "wifis": {iface: spec}}},
            allow_unicode=True,
            sort_keys=False,
        )
        self._write_netplan_text(text, path=self.netplan_path)

    def _write_netplan_text(self, text: str, path: Path | None = None) -> None:
        target = path or self.netplan_path
        _atomic_text(target, text, mode=0o600)

    def _ensure_snapshot(self, iface: str | None = None, legacy_path: Path | None = None) -> None:
        if self.snapshot_path.is_file():
            return
        self.data_root.mkdir(parents=True, exist_ok=True)
        target = legacy_path or self.netplan_path
        if target.is_file():
            payload = {
                "mode": "legacy" if legacy_path is not None else "netplan",
                "targetPath": str(target),
                "absent": False,
                "content": target.read_text(encoding="utf-8"),
            }
        else:
            payload = {
                "mode": "legacy" if legacy_path is not None else "netplan",
                "targetPath": str(target),
                "absent": True,
            }
        if legacy_path is not None:
            payload["iface"] = str(iface or "")
            payload["wpaPath"] = str(self.wpa_supplicant_path)
            if self.wpa_supplicant_path.is_file():
                payload["wpaAbsent"] = False
                payload["wpaContent"] = self.wpa_supplicant_path.read_text(encoding="utf-8")
            else:
                payload["wpaAbsent"] = True
            if self.netplan_path.is_file():
                payload["extraPath"] = str(self.netplan_path)
                payload["extraContent"] = self.netplan_path.read_text(encoding="utf-8")
        _atomic_json(self.snapshot_path, payload)

    def _read_snapshot(self):
        if not self.snapshot_path.is_file():
            return None
        try:
            data = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def _restore_from_snapshot(
        self,
        snap: dict,
        apply_changes: bool = True,
        delete_when_absent: bool = False,
        reload_wpa: bool = False,
    ) -> None:
        target = Path(str(snap.get("targetPath") or self.netplan_path))
        changed = False
        if snap.get("absent"):
            if delete_when_absent:
                try:
                    target.unlink()
                    changed = True
                except FileNotFoundError:
                    pass
        else:
            self._write_netplan_text(str(snap.get("content") or ""), path=target)
            changed = True
        if snap.get("extraPath") and "extraContent" in snap:
            self._write_netplan_text(str(snap.get("extraContent") or ""), path=Path(str(snap["extraPath"])))
            changed = True
        wpa_restored = False
        if snap.get("mode") == "legacy" and snap.get("wpaPath"):
            wpa_target = Path(str(snap["wpaPath"]))
            if snap.get("wpaAbsent"):
                if wpa_target.is_file():
                    try:
                        wpa_target.unlink()
                        wpa_restored = True
                    except FileNotFoundError:
                        pass
            elif "wpaContent" in snap:
                prev_wpa = ""
                if wpa_target.is_file():
                    try:
                        prev_wpa = wpa_target.read_text(encoding="utf-8")
                    except OSError:
                        prev_wpa = ""
                saved_wpa = str(snap.get("wpaContent") or "")
                if prev_wpa != saved_wpa:
                    _atomic_text(wpa_target, saved_wpa, mode=0o600)
                    wpa_restored = True
        if not apply_changes:
            return
        if (reload_wpa or wpa_restored) and snap.get("mode") == "legacy":
            try:
                self._reload_wpa_supplicant(str(snap.get("iface") or ""))
            except NetError:
                pass
        if changed and self._have("netplan"):
            self._apply()

    def _restore_snapshot(self, reload_wpa: bool = False) -> None:
        snap = self._read_snapshot()
        if snap is None:
            return
        if snap.get("absent") and snap.get("mode") != "legacy":
            return
        self._restore_from_snapshot(snap, apply_changes=True, delete_when_absent=False, reload_wpa=reload_wpa)

    def _rollback_failed_save(self, had_snapshot: bool, reload_wpa: bool = False) -> None:
        snap = self._read_snapshot()
        if snap is None:
            return
        try:
            self._restore_from_snapshot(
                snap,
                apply_changes=True,
                delete_when_absent=not had_snapshot,
                reload_wpa=reload_wpa,
            )
        except NetError:
            pass
        if not had_snapshot:
            self._remove_snapshot()

    def _remove_snapshot(self) -> None:
        try:
            self.snapshot_path.unlink()
        except FileNotFoundError:
            return


def reject_busy(is_busy: bool):
    if is_busy:
        return "busy"
    return None


def _sysfs_wireless(name: str) -> bool:
    return (Path("/sys/class/net") / name / "wireless").exists()


def _normalize_mac(raw: str) -> str:
    text = str(raw or "").strip()
    if not _MAC_RE.match(text):
        return ""
    upper = text.upper()
    return "" if upper == "00:00:00:00:00:00" else upper


def _sysfs_mac(name: str) -> str:
    try:
        raw = (Path("/sys/class/net") / name / "address").read_text(encoding="utf-8")
    except OSError:
        return ""
    return _normalize_mac(raw)


def _chosen_wifi(ifaces: list, saved: str):
    if saved and saved in ifaces:
        return saved
    if len(ifaces) == 1:
        return ifaces[0]
    return None


def _address_of(items: list, name: str) -> str:
    for item in items:
        if item["device"] == name:
            return item.get("address") or ""
    return ""


def _check_iface(name: str) -> str:
    text = str(name or "").strip()
    if not _IFACE_RE.match(text) or text == "lo":
        raise NetError("invalid_params")
    return text


def _check_ssid(ssid: str) -> str:
    text = str(ssid or "")
    if not text.strip() or "\n" in text or "\r" in text or "\x00" in text:
        raise NetError("ssid_not_allowed")
    return text


def _summarize_cmd_error(out: str, err: str) -> str:
    lines = [line.strip() for line in (err or "").splitlines() if line.strip()]
    if not lines:
        lines = [line.strip() for line in (out or "").splitlines() if line.strip()]
    if not lines:
        return ""
    return " | ".join(lines[:3])[:240]


def _atomic_text(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    os.chmod(path, mode)


def _deep_merge_netplan(dst: dict, src: dict) -> dict:
    for key, val in src.items():
        if key in dst:
            if isinstance(dst[key], dict) and isinstance(val, dict):
                _deep_merge_netplan(dst[key], val)
            elif key == "addresses" and isinstance(dst[key], list) and isinstance(val, list):
                for item in val:
                    if item not in dst[key]:
                        dst[key].append(item)
            else:
                dst[key] = val
        else:
            dst[key] = val
    return dst


def _construct_merged_node(loader: yaml.SafeLoader, node):
    if isinstance(node, yaml.MappingNode):
        result = {}
        for k_node, v_node in node.value:
            key = loader.construct_object(k_node, deep=True)
            val = _construct_merged_node(loader, v_node)
            if key in result:
                if isinstance(result[key], dict) and isinstance(val, dict):
                    _deep_merge_netplan(result[key], val)
                elif key == "addresses" and isinstance(result[key], list) and isinstance(val, list):
                    for item in val:
                        if item not in result[key]:
                            result[key].append(item)
                else:
                    result[key] = val
            else:
                result[key] = val
        return result
    if isinstance(node, yaml.SequenceNode):
        return [_construct_merged_node(loader, item) for item in node.value]
    return loader.construct_object(node, deep=True)


def _load_netplan_yaml_merged(text: str) -> dict:
    """加载 Netplan YAML 并合并重复键（兼容车端原厂文件里重复的 ethernets / addresses 段）。"""
    if not text or not text.strip():
        return {}
    loader = yaml.SafeLoader(text)
    try:
        root = loader.get_single_node()
        if root is None:
            return {}
        data = _construct_merged_node(loader, root)
        return data if isinstance(data, dict) else {}
    finally:
        loader.dispose()


def _parse_first_cidr(addresses) -> tuple:
    if not isinstance(addresses, list) or not addresses:
        return "", None
    parts = str(addresses[0]).split("/")
    address = parts[0].strip()
    prefix = int(parts[1]) if len(parts) == 2 and parts[1].strip().isdigit() else None
    return address, prefix


def _extract_gateway(spec: dict) -> str:
    gw = str(spec.get("gateway4") or "").strip()
    if gw:
        return gw
    routes = spec.get("routes")
    if isinstance(routes, list):
        for route in routes:
            if isinstance(route, dict) and str(route.get("to") or "").strip() in {"default", "0.0.0.0/0"}:
                via = str(route.get("via") or "").strip()
                if via:
                    return via
    return ""


def _extract_dns_list(spec: dict) -> list:
    ns = spec.get("nameservers")
    if not isinstance(ns, dict):
        return []
    addrs = ns.get("addresses")
    if not isinstance(addrs, list):
        return []
    return [str(item).strip() for item in addrs if str(item).strip()]


def _unescape_wpa_quoted(raw: str) -> str:
    text = raw.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        inner = text[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    return text


def _escape_wpa_quoted(text: str) -> str:
    escaped = str(text).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _parse_wpa_supplicant(text: str):
    match = re.search(r"network\s*=\s*\{(.*?)\}", text or "", re.S)
    if not match:
        return None
    body = match.group(1)
    ssid = ""
    password = ""
    key_mgmt = ""
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, val = stripped.split("=", 1)
        key = key.strip()
        val = val.strip()
        if key == "ssid":
            ssid = _unescape_wpa_quoted(val)
        elif key == "psk":
            password = _unescape_wpa_quoted(val)
        elif key == "key_mgmt":
            key_mgmt = val
    if not ssid:
        return None
    security = "open" if "NONE" in key_mgmt.upper() and not password else "wpa"
    return {"ssid": ssid, "password": password, "security": security}


def _render_wpa_supplicant(old_text: str, ssid: str, password: str, security: str) -> str:
    extra_lines = []
    prefix_text = ""
    suffix_text = ""
    match = re.search(r"network\s*=\s*\{(.*?)\}", old_text or "", re.S)
    has_scan_ssid = False
    if match:
        prefix_text = (old_text[:match.start()]).rstrip()
        suffix_text = (old_text[match.end():]).strip()
        for line in match.group(1).splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            key = stripped.split("=", 1)[0].strip() if "=" in stripped else ""
            if key in {"ssid", "psk", "key_mgmt"}:
                continue
            if key == "scan_ssid":
                has_scan_ssid = True
            extra_lines.append(stripped)
    block_lines = [f"ssid={_escape_wpa_quoted(ssid)}"]
    if security == "open":
        block_lines.append("key_mgmt=NONE")
    else:
        if _HEX64_RE.match(password) and match and f"psk={password}" in match.group(1):
            block_lines.append(f"psk={password}")
        else:
            block_lines.append(f"psk={_escape_wpa_quoted(password)}")
        block_lines.append("key_mgmt=WPA-PSK")
    if not has_scan_ssid:
        block_lines.append("scan_ssid=1")
    block_lines.extend(extra_lines)
    block = "network={\n" + "\n".join(block_lines) + "\n}\n"
    parts = []
    if prefix_text:
        parts.append(prefix_text + "\n")
    parts.append(block)
    if suffix_text:
        parts.append(suffix_text + "\n")
    return "\n".join(part.rstrip("\n") for part in parts) + "\n"


def _update_json(path: Path, mutate) -> None:
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except json.JSONDecodeError as exc:
        raise NetError("jarvis_params_invalid") from exc
    if not isinstance(data, dict):
        raise NetError("jarvis_params_invalid")
    mutate(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _parse_scan(text: str) -> list:
    rows = []
    for block in re.split(r"\n(?=BSS )", text.strip()):
        if not block.startswith("BSS "):
            continue
        security = _security_of(block)
        if security is None:
            continue
        ssid_match = re.search(r"^\s*SSID: (.*)$", block, re.M)
        ssid = ssid_match.group(1).strip() if ssid_match else ""
        if not ssid:
            continue
        signal_match = re.search(r"signal:\s*(-?\d+(?:\.\d+)?)\s*dBm", block)
        dbm = float(signal_match.group(1)) if signal_match else -100
        percent = dbm_to_percent(dbm)
        rows.append({
            "ssid": ssid,
            "signal": percent,
            "bars": signal_bars(percent),
            "security": security,
            "inUse": False,
        })
    return rows


def _security_of(block: str):
    if "802.1X" in block:
        return None
    suites = " ".join(re.findall(r"Authentication suites:\s*(.+)", block))
    if "PSK" in suites:
        return "wpa"
    has_wpa = "RSN:" in block or re.search(r"^\s*WPA:", block, re.M) is not None
    if re.search(r"capability:.*\bPrivacy\b", block) and not has_wpa:
        return None
    if has_wpa:
        return None
    return "open"


def _collapse_hotspots(rows: list, link_ssid: str) -> list:
    best = {}
    for row in rows:
        item = dict(row)
        item["inUse"] = bool(link_ssid) and item["ssid"] == link_ssid
        current = best.get(item["ssid"])
        if current is None:
            best[item["ssid"]] = item
            continue
        if item["inUse"] and not current["inUse"]:
            best[item["ssid"]] = item
        elif item["inUse"] == current["inUse"] and item["signal"] > current["signal"]:
            best[item["ssid"]] = item
    return sorted(best.values(), key=lambda item: (not item["inUse"], -item["signal"], item["ssid"]))


def _link_ssid(text: str) -> str:
    if "Not connected" in text:
        return ""
    match = re.search(r"^\s*SSID: (.*)$", text, re.M)
    return match.group(1).strip() if match else ""


def _ping_received(text: str) -> int:
    match = re.search(r"(\d+)\s+received", text)
    return int(match.group(1)) if match else 0
