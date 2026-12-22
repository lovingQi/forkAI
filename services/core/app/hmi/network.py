"""车载屏网络设置。

Ubuntu 服务器版不启用 NetworkManager。无线扫描用 iw，连接只写一份 netplan 文件。
Jarvis 参数只改 info.json 的 network 与 service.json 的 robot_ip，进程重启后才重新读取。
"""
import ipaddress
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import yaml

_PREFERRED_METRIC = 1
_OTHER_METRIC = 1000
_IFACE_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,15}$")
_MAC_RE = re.compile(r"^[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}$")
_CONNECT_POLLS = 20


class NetError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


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
        self.data_root = Path(data_root)
        self.snapshot_path = self.data_root / "wifi-snapshot.json"
        self._run = run or _default_run
        self._have = have or shutil.which
        self._is_wireless = is_wireless or _sysfs_wireless
        self._sleep = sleep or time.sleep
        self.running_robot_ip = self._read_robot_ip()

    def restore_on_startup(self) -> None:
        snap = self._read_snapshot()
        if snap is None:
            return
        if snap.get("absent"):
            self._remove_snapshot()
            return
        self._write_netplan_text(str(snap.get("content") or ""))
        if not self._have("netplan"):
            return
        self._apply()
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
        secret = self._password_for(ssid, password, security)
        self._ensure_snapshot()
        self._write_wifi_yaml(iface, ssid, secret, dhcp=True, address="", gateway="", dns="")
        try:
            self._apply()
            lease = self._wait_lease(iface)
        except NetError:
            self._restore_snapshot()
            raise
        if not lease:
            self._restore_snapshot()
            raise NetError("connect_failed")
        self._remember_wifi_iface(iface)
        return lease

    def cancel(self) -> None:
        snap = self._read_snapshot()
        if snap is None:
            return
        if snap.get("absent"):
            self._remove_snapshot()
            return
        self._write_netplan_text(str(snap.get("content") or ""))
        if self._have("netplan"):
            self._apply()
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
        secret = self._password_for(ssid, password, security)
        mode = str(method or "manual").strip().lower()
        if mode == "auto":
            prev_ip, _prev_prefix, prev_dynamic = self._live_addr_info(iface)
            had_snapshot = self.snapshot_path.is_file()
            self._ensure_snapshot()
            self._write_wifi_yaml(iface, ssid, secret, dhcp=True, address="", gateway="", dns="")
            try:
                self._apply()
                lease = self._wait_lease(
                    iface,
                    wait_for_change_from=prev_ip if (prev_ip and not prev_dynamic) else "",
                )
            except NetError:
                self._rollback_failed_save(had_snapshot)
                raise
            if not lease:
                self._rollback_failed_save(had_snapshot)
                raise NetError("connect_failed")
            self._remember_wifi_iface(iface)
            self._remove_snapshot()
            return lease
        if mode != "manual":
            raise NetError("invalid_params")
        prefix = netmask_prefix(netmask)
        ip_clean = _ipv4(ip)
        address = f"{ip_clean}/{prefix}"
        gateway = _ipv4(gateway)
        dns = _ipv4(dns)
        self._write_wifi_yaml(iface, ssid, secret, dhcp=False, address=address, gateway=gateway, dns=dns)
        self._apply()
        self._remember_wifi_iface(iface)
        self._remove_snapshot()
        return {
            "ip": ip_clean,
            "netmask": prefix_to_netmask(prefix),
            "gateway": gateway,
            "dns": dns,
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

    def _password_for(self, ssid: str, password: str, security: str) -> str:
        if security == "open":
            return ""
        if security != "wpa":
            raise NetError("invalid_params")
        text = str(password or "")
        if text:
            return text
        current = self._load_netplan()
        if current and current.get("ssid") == ssid and current.get("password"):
            return str(current["password"])
        raise NetError("invalid_params")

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
        saved = self._load_netplan()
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
        saved = self._load_netplan()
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
        code, _out, _err = self._run(["netplan", "apply"], timeout=40)
        if code != 0:
            raise NetError("command_failed")

    def _load_netplan(self):
        if not self.netplan_path.is_file():
            return None
        try:
            data = yaml.safe_load(self.netplan_path.read_text(encoding="utf-8")) or {}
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
        address = ""
        prefix = None
        addresses = spec.get("addresses") or []
        if addresses:
            parts = str(addresses[0]).split("/")
            address = parts[0]
            if len(parts) == 2 and parts[1].isdigit():
                prefix = int(parts[1])
        dns_list = ((spec.get("nameservers") or {}).get("addresses") or []) if isinstance(spec.get("nameservers"), dict) else []
        return {
            "iface": str(iface),
            "ssid": str(ssid),
            "password": password,
            "dhcp": bool(spec.get("dhcp4")),
            "ip": address,
            "netmask": prefix_to_netmask(prefix) if prefix is not None else "",
            "gateway": str(spec.get("gateway4") or ""),
            "dns": str(dns_list[0]) if dns_list else "",
        }

    def _write_wifi_yaml(self, iface: str, ssid: str, password: str, dhcp: bool, address: str, gateway: str, dns: str) -> None:
        point = {"password": password} if password else {}
        spec = {"dhcp4": dhcp, "access-points": {ssid: point}}
        if not dhcp:
            spec["addresses"] = [address]
            spec["gateway4"] = gateway
            spec["nameservers"] = {"addresses": [dns]}
        text = yaml.safe_dump(
            {"network": {"version": 2, "wifis": {iface: spec}}},
            allow_unicode=True,
            sort_keys=False,
        )
        self._write_netplan_text(text)

    def _write_netplan_text(self, text: str) -> None:
        self.netplan_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.netplan_path.with_suffix(self.netplan_path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.netplan_path)
        os.chmod(self.netplan_path, 0o600)

    def _ensure_snapshot(self) -> None:
        if self.snapshot_path.is_file():
            return
        self.data_root.mkdir(parents=True, exist_ok=True)
        if self.netplan_path.is_file():
            payload = {"absent": False, "content": self.netplan_path.read_text(encoding="utf-8")}
        else:
            payload = {"absent": True}
        _atomic_json(self.snapshot_path, payload)

    def _read_snapshot(self):
        if not self.snapshot_path.is_file():
            return None
        try:
            data = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def _restore_snapshot(self) -> None:
        snap = self._read_snapshot()
        if snap is None or snap.get("absent"):
            return
        self._write_netplan_text(str(snap.get("content") or ""))
        if self._have("netplan"):
            self._apply()

    def _rollback_failed_save(self, had_snapshot: bool) -> None:
        snap = self._read_snapshot()
        if snap is None:
            return
        if snap.get("absent"):
            if not had_snapshot:
                try:
                    self.netplan_path.unlink()
                except FileNotFoundError:
                    pass
                if self._have("netplan"):
                    try:
                        self._apply()
                    except NetError:
                        pass
                self._remove_snapshot()
            return
        self._write_netplan_text(str(snap.get("content") or ""))
        if self._have("netplan"):
            try:
                self._apply()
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
    if not text.strip() or "\n" in text or "\x00" in text:
        raise NetError("ssid_not_allowed")
    return text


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
