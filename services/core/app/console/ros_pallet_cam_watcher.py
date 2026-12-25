#!/usr/bin/env python3
"""只读/受控 ROS 栈板相机第一视角旁路采集器（运行于系统 Python 3.8 + ROS Noetic 环境）。

按需由 forkai-core 拉起，平时不运行（零 CPU/零带宽）：
- 订阅 /vzense_camera_node/rgb/image_raw 或 /vzense_camera_node/depth/image_raw（sensor_msgs/Image）
- 订阅 /vzense_camera_node/rgb/camera_info（sensor_msgs/CameraInfo，仅取内参元信息）
- 接收 stdin JSON 行指令：
  - {"cmd":"mode","mode":"rgb"|"depth"} 切换订阅话题（同一时刻仅订一路）
  - {"cmd":"enable","enable":true|false,"req_id":"..."} 调用 /vzense_camera_node/enable (std_srvs/SetBool)
  - {"cmd":"stop"} 优雅退出
- 输出二进制/行混合帧至 stdout：
  - 状态/响应行：b"J " + json_bytes + b"\n"
  - 图像帧：b"F " + meta_json_bytes + b"\n" + jpeg_bytes（meta.len == len(jpeg_bytes)）
"""
import argparse
import json
import signal
import sys
import threading
import time

_STOP = threading.Event()
_OUT_LOCK = threading.Lock()


def _on_signal(_signum, _frame):
    _STOP.set()


def _emit_json(obj: dict) -> bool:
    line = b"J " + json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    with _OUT_LOCK:
        try:
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()
            return True
        except BrokenPipeError:
            return False


def _emit_frame(meta: dict, payload: bytes) -> bool:
    meta = dict(meta)
    meta["len"] = len(payload)
    head = b"F " + json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    with _OUT_LOCK:
        try:
            sys.stdout.buffer.write(head)
            sys.stdout.buffer.write(payload)
            sys.stdout.buffer.flush()
            return True
        except BrokenPipeError:
            return False


def _decode_rgb(msg, np, cv2):
    enc = str(getattr(msg, "encoding", "") or "").lower()
    h = int(msg.height)
    w = int(msg.width)
    step = int(msg.step)
    if h <= 0 or w <= 0 or not msg.data:
        return None
    raw = np.frombuffer(msg.data, dtype=np.uint8)
    if enc in ("bgr8", "rgb8"):
        if step < w * 3 or raw.size < h * step:
            return None
        arr = raw[: h * step].reshape(h, step)[:, : w * 3].reshape(h, w, 3)
        if enc == "rgb8":
            return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
        return arr
    if enc in ("bgra8", "rgba8"):
        if step < w * 4 or raw.size < h * step:
            return None
        arr = raw[: h * step].reshape(h, step)[:, : w * 4].reshape(h, w, 4)
        code = cv2.COLOR_RGBA2BGR if enc == "rgba8" else cv2.COLOR_BGRA2BGR
        return cv2.cvtColor(arr, code)
    if enc in ("mono8", "8uc1"):
        if step < w or raw.size < h * step:
            return None
        arr = raw[: h * step].reshape(h, step)[:, :w]
        return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    if enc in ("yuv422", "uyvy"):
        if step < w * 2 or raw.size < h * step:
            return None
        arr = raw[: h * step].reshape(h, step)[:, : w * 2].reshape(h, w, 2)
        return cv2.cvtColor(arr, cv2.COLOR_YUV2BGR_UYVY)
    if enc == "yuyv":
        if step < w * 2 or raw.size < h * step:
            return None
        arr = raw[: h * step].reshape(h, step)[:, : w * 2].reshape(h, w, 2)
        return cv2.cvtColor(arr, cv2.COLOR_YUV2BGR_YUYV)
    return None


def _decode_depth(msg, np, cv2):
    enc = str(getattr(msg, "encoding", "") or "").lower()
    h = int(msg.height)
    w = int(msg.width)
    step = int(msg.step)
    if h <= 0 or w <= 0 or not msg.data:
        return None
    if enc in ("16uc1", "mono16"):
        if step < w * 2 or len(msg.data) < h * step:
            return None
        raw = np.frombuffer(msg.data, dtype=np.uint8)[: h * step].reshape(h, step)[:, : w * 2]
        dt = np.dtype(">u2") if getattr(msg, "is_bigendian", 0) else np.dtype("<u2")
        depth_mm = np.ascontiguousarray(raw).view(dt).reshape(h, w)
        valid = depth_mm > 0
        # 200mm ~ 4000mm 映射到伪彩，近暖远冷
        clipped = np.clip(depth_mm.astype(np.float32), 200.0, 4000.0)
        norm = ((4000.0 - clipped) / (4000.0 - 200.0) * 255.0).astype(np.uint8)
        norm[~valid] = 0
    elif enc == "32fc1":
        if step < w * 4 or len(msg.data) < h * step:
            return None
        raw = np.frombuffer(msg.data, dtype=np.uint8)[: h * step].reshape(h, step)[:, : w * 4]
        dt = np.dtype(">f4") if getattr(msg, "is_bigendian", 0) else np.dtype("<f4")
        depth_m = np.ascontiguousarray(raw).view(dt).reshape(h, w)
        valid = np.isfinite(depth_m) & (depth_m > 0.05)
        clipped = np.clip(np.where(valid, depth_m, 4.0), 0.2, 4.0)
        norm = ((4.0 - clipped) / (4.0 - 0.2) * 255.0).astype(np.uint8)
        norm[~valid] = 0
    else:
        return _decode_rgb(msg, np, cv2)

    cmap = getattr(cv2, "COLORMAP_TURBO", cv2.COLORMAP_JET)
    colored = cv2.applyColorMap(norm, cmap)
    colored[~valid] = (14, 18, 22)
    return colored


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rgb-topic", default="/vzense_camera_node/rgb/image_raw")
    parser.add_argument("--depth-topic", default="/vzense_camera_node/depth/image_raw")
    parser.add_argument("--info-topic", default="/vzense_camera_node/rgb/camera_info")
    parser.add_argument("--enable-service", default="/vzense_camera_node/enable")
    parser.add_argument("--calib-topic", default="/pallet_calibration_topic")
    parser.add_argument("--calib-param-ns", default="/pallet_process_node")
    parser.add_argument("--mode", default="rgb", choices=["rgb", "depth", "detect"])
    parser.add_argument("--fps", type=float, default=8.0)
    parser.add_argument("--max-width", type=int, default=640)
    parser.add_argument("--quality", type=int, default=75)
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    try:
        import cv2
        import numpy as np
        import rosgraph
        import rospy
        from sensor_msgs.msg import CameraInfo, Image
        from std_srvs.srv import SetBool
    except Exception as exc:
        _emit_json({"event": "unavailable", "reason": str(exc)})
        return 2

    try:
        rosgraph.Master("/forkai_pallet_cam_watcher").getPid()
    except Exception as exc:
        _emit_json({"event": "unavailable", "reason": f"rosmaster_unreachable: {exc}"})
        return 3

    rospy.init_node("forkai_pallet_cam_watcher", anonymous=True, disable_signals=True)

    target_fps = max(1.0, min(20.0, float(args.fps)))
    min_interval = 1.0 / target_fps
    max_width = max(160, min(1280, int(args.max_width)))
    jpeg_quality = max(35, min(95, int(args.quality)))

    lock = threading.Lock()
    state = {
        "mode": args.mode,
        "last_emit": 0.0,
        "fps_window": [],
        "intrinsics": None,
        "calibration": None,
        "sub": None,
    }

    def _emit_calib(calib: dict):
        with lock:
            intr = state["intrinsics"]
            if intr is not None:
                if intr.get("w", 0) > 0 and intr.get("h", 0) > 0:
                    calib = dict(calib)
                    calib.setdefault("calibWidth", int(intr["w"]))
                    calib.setdefault("calibHeight", int(intr["h"]))
            state["calibration"] = calib
        _emit_json({"event": "calibration", "calibration": calib})

    def _read_calib_from_params():
        ns = str(args.calib_param_ns or "/pallet_process_node").rstrip("/")
        candidates = [ns]
        if ns != "/pallet_camera_node":
            candidates.append("/pallet_camera_node")
        keys = ("fx", "fy", "cx", "cy", "pos_x", "pos_y", "pos_z", "rot_x", "rot_y", "rot_z")
        for base in candidates:
            try:
                vals = {}
                ok = True
                for k in keys:
                    p = f"{base}/{k}"
                    if not rospy.has_param(p):
                        ok = False
                        break
                    vals[k] = float(rospy.get_param(p))
                if ok and vals["fx"] > 0 and vals["fy"] > 0:
                    return {
                        "source": "ros_param",
                        "fx": vals["fx"],
                        "fy": vals["fy"],
                        "cx": vals["cx"],
                        "cy": vals["cy"],
                        "posX": vals["pos_x"],
                        "posY": vals["pos_y"],
                        "posZ": vals["pos_z"],
                        "rotX": vals["rot_x"],
                        "rotY": vals["rot_y"],
                        "rotZ": vals["rot_z"],
                    }
            except Exception:
                continue
        return None

    def on_calib(msg):
        try:
            fx = float(getattr(msg, "fx", 0.0))
            fy = float(getattr(msg, "fy", 0.0))
            if fx <= 0 or fy <= 0:
                return
            _emit_calib(
                {
                    "source": "ros_topic",
                    "fx": fx,
                    "fy": fy,
                    "cx": float(getattr(msg, "cx", 0.0)),
                    "cy": float(getattr(msg, "cy", 0.0)),
                    "posX": float(getattr(msg, "pos_x", 0.0)),
                    "posY": float(getattr(msg, "pos_y", 0.0)),
                    "posZ": float(getattr(msg, "pos_z", 0.0)),
                    "rotX": float(getattr(msg, "rot_x", 0.0)),
                    "rotY": float(getattr(msg, "rot_y", 0.0)),
                    "rotZ": float(getattr(msg, "rot_z", 0.0)),
                }
            )
        except Exception:
            pass

    def on_info(msg):
        k = list(getattr(msg, "K", ()) or ())
        if len(k) >= 9 and k[0] > 0 and k[4] > 0:
            reemit = None
            with lock:
                state["intrinsics"] = {
                    "fx": float(k[0]),
                    "fy": float(k[4]),
                    "cx": float(k[2]),
                    "cy": float(k[5]),
                    "w": int(msg.width),
                    "h": int(msg.height),
                }
                if state["calibration"] is not None and int(msg.width) > 0 and int(msg.height) > 0:
                    if (
                        state["calibration"].get("calibWidth") != int(msg.width)
                        or state["calibration"].get("calibHeight") != int(msg.height)
                    ):
                        state["calibration"] = dict(
                            state["calibration"],
                            calibWidth=int(msg.width),
                            calibHeight=int(msg.height),
                        )
                        reemit = state["calibration"]
            if reemit is not None:
                _emit_json({"event": "calibration", "calibration": reemit})

    def on_image(msg, mode_name: str):
        if _STOP.is_set():
            return
        now = time.monotonic()
        with lock:
            if state["mode"] != mode_name:
                return
            if now - state["last_emit"] < min_interval:
                return
            state["last_emit"] = now
            intr = state["intrinsics"]

        bgr = _decode_depth(msg, np, cv2) if mode_name == "depth" else _decode_rgb(msg, np, cv2)
        if bgr is None:
            return
        orig_h, orig_w = bgr.shape[:2]
        if orig_w > max_width:
            scale = max_width / float(orig_w)
            new_h = max(1, int(round(orig_h * scale)))
            bgr = cv2.resize(bgr, (max_width, new_h), interpolation=cv2.INTER_AREA)
        out_h, out_w = bgr.shape[:2]
        ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
        if not ok:
            return
        payload = buf.tobytes()

        with lock:
            win = state["fps_window"]
            win.append(now)
            cutoff = now - 2.0
            while win and win[0] < cutoff:
                win.pop(0)
            if len(win) >= 2:
                span = max(0.25, win[-1] - win[0])
                fps = round((len(win) - 1) / span, 1)
            else:
                fps = round(target_fps, 1)

        meta = {
            "mime": "image/jpeg",
            "mode": mode_name,
            "width": out_w,
            "height": out_h,
            "origWidth": orig_w,
            "origHeight": orig_h,
            "encoding": str(getattr(msg, "encoding", "") or ""),
            "fps": fps,
            "tsMs": int(time.time() * 1000),
            "mock": False,
        }
        if intr is not None:
            meta["intrinsics"] = intr
        if not _emit_frame(meta, payload):
            _STOP.set()

    def subscribe_mode(mode_name: str):
        with lock:
            old_sub = state["sub"]
            state["sub"] = None
            state["mode"] = mode_name
            state["last_emit"] = 0.0
            state["fps_window"] = []
        if old_sub is not None:
            try:
                old_sub.unregister()
            except Exception:
                pass
        if mode_name == "detect":
            _emit_json({"event": "subscribed", "mode": "detect", "topic": ""})
            return
        topic = args.depth_topic if mode_name == "depth" else args.rgb_topic
        sub = rospy.Subscriber(
            topic,
            Image,
            callback=lambda m, mn=mode_name: on_image(m, mn),
            queue_size=1,
            buff_size=2**22,
        )
        with lock:
            state["sub"] = sub
        _emit_json({"event": "subscribed", "mode": mode_name, "topic": topic})

    def call_enable(enable: bool, req_id: str):
        try:
            rospy.wait_for_service(args.enable_service, timeout=2.5)
            proxy = rospy.ServiceProxy(args.enable_service, SetBool)
            resp = proxy(bool(enable))
            _emit_json(
                {
                    "event": "enable_result",
                    "req_id": req_id,
                    "ok": bool(getattr(resp, "success", False)),
                    "message": str(getattr(resp, "message", "") or ""),
                    "enable": bool(enable),
                }
            )
        except Exception as exc:
            _emit_json(
                {
                    "event": "enable_result",
                    "req_id": req_id,
                    "ok": False,
                    "message": str(exc),
                    "enable": bool(enable),
                }
            )

    sub_info = rospy.Subscriber(args.info_topic, CameraInfo, on_info, queue_size=1)
    sub_calib = None
    init_calib = _read_calib_from_params()
    if init_calib is not None:
        _emit_calib(init_calib)
    try:
        from pallet_detect.msg import PalletCalibration

        if args.calib_topic:
            sub_calib = rospy.Subscriber(args.calib_topic, PalletCalibration, on_calib, queue_size=1)
    except Exception:
        sub_calib = None
    subscribe_mode(args.mode)
    _emit_json(
        {
            "event": "ready",
            "mode": args.mode,
            "rgbTopic": args.rgb_topic,
            "depthTopic": args.depth_topic,
            "enableService": args.enable_service,
        }
    )

    def stdin_loop():
        while not _STOP.is_set():
            line = sys.stdin.readline()
            if not line:
                _STOP.set()
                break
            line = line.strip()
            if not line:
                continue
            try:
                cmd_obj = json.loads(line)
            except Exception:
                continue
            if not isinstance(cmd_obj, dict):
                continue
            cmd = cmd_obj.get("cmd")
            if cmd == "stop":
                _STOP.set()
                break
            if cmd == "mode":
                m = str(cmd_obj.get("mode") or "rgb").lower()
                if m in ("rgb", "depth", "detect"):
                    subscribe_mode(m)
            elif cmd == "enable":
                en = bool(cmd_obj.get("enable"))
                req_id = str(cmd_obj.get("req_id") or "")
                threading.Thread(target=call_enable, args=(en, req_id), daemon=True).start()

    reader = threading.Thread(target=stdin_loop, daemon=True)
    reader.start()

    try:
        while not _STOP.is_set() and not rospy.is_shutdown():
            time.sleep(0.1)
    finally:
        with lock:
            sub = state["sub"]
            state["sub"] = None
        for s in (sub, sub_info, sub_calib):
            if s is not None:
                try:
                    s.unregister()
                except Exception:
                    pass
        try:
            rospy.signal_shutdown("stop")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
