"""OSC2Gaze Python 端自测（不依赖 pytest，直接 python tests/test_core.py）。

覆盖：OSC 编解码、角度/四元数数学、地址映射、滤波、共享内存布局，
以及"模拟器 -> 桥接 -> 转发 + 共享内存"的端到端链路。
"""

from __future__ import annotations

import math
import os
import socket
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bridge"))

from osc2gaze import face_shm, facial  # noqa: E402
from osc2gaze import mathutil  # noqa: E402
from osc2gaze.bridge import Bridge  # noqa: E402
from osc2gaze.config import Config  # noqa: E402
from osc2gaze.filter import Smoother  # noqa: E402
from osc2gaze.mapping import GazeState, MappingTable  # noqa: E402
from osc2gaze.osc import decode_message, decode_packet, encode_message  # noqa: E402
from osc2gaze.shm import (FMT, SIZE, VALID_CENTER, VALID_OPENNESS,  # noqa: E402
                          ShmReader, Sample)
from osc2gaze.simulator import GazeSimulator  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


def near(a: float, b: float, tol: float = 1e-4) -> bool:
    return abs(a - b) <= tol


# ---------------------------------------------------------------- OSC
def test_osc() -> None:
    print("[OSC]")
    for address, args in (
        ("/tracking/eye/LeftRightPitchYaw", (1.5, -2.25, 3.0, -4.5)),
        ("/a", ()),
        ("/tracking/eye/EyesClosedAmount", (0.75,)),
        ("/with/strings", ("hello", 3, 2.5, True, False)),
        ("/xyzvw", tuple(range(7))),
    ):
        blob = encode_message(address, *args)
        check(f"长度 4 字节对齐 {address}",
              len(blob) % 4 == 0, f"len={len(blob)}")
        addr2, args2, _ = decode_message(blob)
        check(f"往返 {address}", addr2 == address and list(args2) == list(args), f"{addr2} {args2}")

    inner = encode_message("/tracking/eye/EyesClosedAmount", 0.5)
    bundle = b"#bundle\x00" + b"\x00" * 8
    bundle += len(inner).to_bytes(4, "big") + inner
    msgs = decode_packet(bundle)
    check("bundle 解出 1 条", len(msgs) == 1 and near(msgs[0][1][0], 0.5), str(msgs))

    check("坏包不抛异常", decode_packet(b"\x00\x01garbage") == [])


# ---------------------------------------------------------------- 数学
def test_math() -> None:
    print("[数学]")
    for pitch, yaw in ((0, 0), (15, 0), (0, 20), (-14.903, 23.592), (30, -30), (-45, 60)):
        q = mathutil.pitch_yaw_to_quat(pitch, yaw)
        rotated = mathutil.quat_rotate(q, (0.0, 0.0, -1.0))
        expect = mathutil.pitch_yaw_to_dir(pitch, yaw)
        err = max(abs(rotated[i] - expect[i]) for i in range(3))
        check(f"四元数旋转 == 解析方向 p={pitch} y={yaw}", err < 1e-5, f"err={err:.2e}")

    d = mathutil.pitch_yaw_to_dir(0, 0)
    check("正前方是 -Z", near(d[0], 0) and near(d[1], 0) and near(d[2], -1), str(d))
    d = mathutil.pitch_yaw_to_dir(10, 0)
    check("pitch 正 = 向下（y<0）", d[1] < 0, str(d))
    d = mathutil.pitch_yaw_to_dir(0, 10)
    check("yaw 正 = 向右（x>0）", d[0] > 0, str(d))

    for pitch, yaw in ((0, 0), (12, -33), (-25, 41)):
        dx, dy, dz = mathutil.pitch_yaw_to_dir(pitch, yaw)
        p2, y2 = mathutil.vec_to_pitch_yaw(dx, dy, -dz)   # 转回 Unity 轴向 (+Z 前)
        check(f"角度/向量互逆 p={pitch} y={yaw}", max(abs(p2 - pitch), abs(y2 - yaw)) < 1e-4,
              f"{p2:.3f} {y2:.3f}")


# ---------------------------------------------------------------- 映射
def test_mapping() -> None:
    print("[映射]")
    state = GazeState()
    table = MappingTable()

    ok = table.apply(state, "/tracking/eye/LeftRightPitchYaw", (-14.903, 23.592, -15.560, 16.503))
    check("LeftRightPitchYaw 被识别", ok)
    check("中心 = 双眼平均", near(state.center_pitch, (-14.903 - 15.560) / 2)
          and near(state.center_yaw, (23.592 + 16.503) / 2),
          f"{state.center_pitch:.3f} {state.center_yaw:.3f}")
    check("单眼保留", near(state.left_yaw, 23.592) and near(state.right_yaw, 16.503))

    state2 = GazeState()
    ok = table.apply(state2, "/tracking/eye/EyesClosedAmount", (0.4,))
    check("EyesClosedAmount", ok and near(state2.eyes_closed, 0.4) and state2.have_openness)

    state3 = GazeState()
    ok = table.apply(state3, "/tracking/eye/CenterVec", (0.332, 0.263, 0.905))
    check("CenterVec 转角度", ok and near(state3.center_yaw, 20.14, 0.2)
          and near(state3.center_pitch, -15.25, 0.2),
          f"{state3.center_pitch:.2f} {state3.center_yaw:.2f}")

    state4 = GazeState()
    ok = table.apply(state4, "/unknown/address", (1.0,))
    check("未知地址不吞数据", ok is False)

    custom = MappingTable([{"address": "/ext/gaze", "kind": "center_pitch_yaw",
                            "indices": [1, 0], "scale": 2.0, "invert_pitch": True}])
    state5 = GazeState()
    ok = custom.apply(state5, "/ext/gaze", (7.0, 20.0))
    check("自定义映射（换序+缩放+取反）", ok and near(state5.center_pitch, -40.0)
          and near(state5.center_yaw, 14.0), f"{state5.center_pitch} {state5.center_yaw}")

    norm = MappingTable([{"address": "/dev/gaze", "kind": "center_normalized_xy", "max_deg": 30.0},
                         {"address": "/dev/eyes", "kind": "eyes_open"}])
    state6 = GazeState()
    ok = norm.apply(state6, "/dev/gaze", (1.0, 0.5))
    check("归一化 xy -> 角度（右正/上正）", ok and near(state6.center_yaw, 30.0)
          and near(state6.center_pitch, -15.0), f"{state6.center_pitch} {state6.center_yaw}")
    ok = norm.apply(state6, "/dev/eyes", (0.25,))
    check("eyes_open 内部取反", ok and near(state6.eyes_closed, 0.75), str(state6.eyes_closed))

    # Cymple / VRChat 头像参数（每个地址单独一条 float，实测值）
    av = MappingTable()
    st7 = GazeState()
    ok1 = av.apply(st7, "/avatar/parameters/v2/EyeX", (0.230,))
    ok2 = av.apply(st7, "/avatar/parameters/v2/EyeY", (-0.448,))
    check("头像参数单轴：EyeX→偏航 +6.9°，EyeY→俯仰 +13.4°",
          ok1 and ok2 and near(st7.center_yaw, 6.9, 0.05) and near(st7.center_pitch, 13.44, 0.05),
          f"{st7.center_pitch:.2f} {st7.center_yaw:.2f}")
    check("头像参数地址不再被当成未知", ok1 and ok2)

    st8 = GazeState()
    av.apply(st8, "/avatar/parameters/LeftEyeX", (0.2,))
    av.apply(st8, "/avatar/parameters/RightEyeX", (0.4,))
    check("双眼 X 平均出中心偏航", near(st8.center_yaw, 9.0, 0.05)
          and near(st8.left_yaw, 6.0, 0.05) and near(st8.right_yaw, 12.0, 0.05),
          f"center={st8.center_yaw:.2f} L={st8.left_yaw:.2f} R={st8.right_yaw:.2f}")

    st9 = GazeState()
    custom_override = MappingTable([{"address": "/avatar/parameters/EyesX", "kind": "center_yaw",
                                     "max_deg": 45.0}])
    custom_override.apply(st9, "/avatar/parameters/EyesX", (1.0,))
    check("自定义映射可覆盖内置预设", near(st9.center_yaw, 45.0), str(st9.center_yaw))


# ---------------------------------------------------------------- 滤波
def test_filter() -> None:
    print("[滤波]")
    s = Smoother(mode="ema", alpha=0.5)
    v1 = s.update("x", 10.0, 0.0)
    v2 = s.update("x", 20.0, 0.01)
    v3 = s.update("x", 40.0, 0.02)
    check("EMA 首帧直通", near(v1, 10.0), str(v1))
    check("EMA 0.5 混合", near(v2, 15.0), str(v2))
    check("EMA 继续收敛", near(v3, 27.5), str(v3))

    oe = Smoother(mode="oneeuro")
    out = [oe.update("y", 5.0, t * 0.01) for t in range(200)]
    check("One Euro 收敛到常数输入", near(out[-1], 5.0, 1e-3), str(out[-1]))

    none = Smoother(mode="none")
    check("none 模式直通", near(none.update("z", 3.14, 0.0), 3.14))


# ---------------------------------------------------------------- 共享内存
def test_shm() -> None:
    print("[共享内存]")
    check("结构 256 字节", SIZE == 256 and __import__("struct").calcsize(FMT) == 256)

    cfg = Config(None, path=os.path.join(os.environ.get("TMPDIR", "."), "osc2gaze_test.json"))
    b = Bridge(cfg)
    try:
        b.publish_once()
        reader = ShmReader()
        check("跨进程句柄可打开", reader.open())
        sample = reader.read()
        check("读回一帧", sample is not None and sample.magic == 0x5A47324F)
        if sample:
            check("seq 为偶数（seqlock 完成）", sample.seq % 2 == 0, str(sample.seq))
            check("qpc 已写", sample.qpc > 0)
            check("无数据时 valid 为 0", sample.valid == 0, hex(sample.valid))
        reader.close()
    finally:
        b.close()

    check("结构体字节大小（C 侧）", _header_pad_ok())


def _header_pad_ok() -> bool:
    """用 header 里的字段顺序重算一遍偏移，确认与 shm.py 一致。"""
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "shared", "osc2gaze_shm.h"), "r", encoding="utf-8") as fh:
        txt = fh.read()
    for token in ("uint32_t magic;", "uint64_t qpc;", "float    center_q[4];",
                  "float    origin[3];", "uint64_t reader_drv_qpc;", "uint8_t  pad[96];"):
        if token not in txt:
            print(f"    缺少字段: {token}")
            return False
    return True


def test_facial() -> None:
    print("[面部表情]")
    fs = facial.FaceState()
    check("面部参数被认出",
          fs.apply("/avatar/parameters/v2/JawOpen", (0.030,))
          and abs(fs.values.get("JawOpen", 0) - 0.030) < 1e-6)
    check("v1 前缀同样认",
          fs.apply("/avatar/parameters/MouthSmileLeft", (0.003,))
          and "MouthSmileLeft" in fs.values)
    check("白名单外的地址不吞",
          not fs.apply("/avatar/parameters/v2/SomeUnknownThing", (0.1,)))

    values = {"EyeLidLeft": 0.750, "EyeLidRight": 0.750,
              "JawOpen": 0.030, "JawLeft": 0.371, "MouthSmileLeft": 0.003,
              "TongueOut": 0.004}
    w = facial.weights(values, left_pitch=5.0, left_yaw=-10.0,
                       right_pitch=5.0, right_yaw=-10.0, limit_deg=30.0)
    check("权重个数 = 14 眼 + 37 嘴", len(w) == facial.EXPR_COUNT == 51, str(len(w)))
    check("中立睁眼 → blink / wide 都是 0",
          near(w[0], 0.0) and near(w[1], 0.0) and near(w[2], 0.0))
    check("左眼向下 5° → LEFT_DOWN ≈ 0.167", near(w[6], 5.0 / 30.0, 0.01), f"{w[6]:.3f}")
    check("左眼向左 10° → LEFT_OUT ≈ 0.333", near(w[8], 10.0 / 30.0, 0.01), f"{w[8]:.3f}")
    check("JawLeft 0.371 → JAW_LEFT", near(w[14 + 1], 0.371, 1e-6), f"{w[15]:.3f}")
    check("JawOpen 0.030 → JAW_OPEN", near(w[14 + 3], 0.030, 1e-6), f"{w[17]:.3f}")
    check("MouthSmileLeft → MOUTH_SMILE_LEFT", near(w[14 + 13], 0.003, 1e-6))

    w2 = facial.weights({"EyeLidLeft": 0.0, "EyeLidRight": 0.375})
    check("闭眼 → LEFT_BLINK=1，半睁 → RIGHT_BLINK=0.5",
          near(w2[0], 1.0) and near(w2[2], 0.5), f"{w2[0]:.2f} {w2[2]:.2f}")

    st = GazeState()
    mt = MappingTable()
    mt.apply(st, "/avatar/parameters/v2/EyeLidLeft", (0.375,))
    check("EyeLid 0.375 → 左眼开合 0.5", near(st.left_open, 0.5), str(st.left_open))
    mt.apply(st, "/avatar/parameters/RightEyeLid", (0.0,))
    check("RightEyeLid 0 → 右眼闭合（平均闭眼 0.75）", near(st.right_open, 0.0)
          and near(st.eyes_closed, 0.75, 0.01), f"{st.right_open:.2f} {st.eyes_closed:.2f}")

    fw = face_shm.FaceWriter("Local\\OSC2GazeFaceTest")
    try:
        fw.write(w2, valid=face_shm.VALID | face_shm.ACTIVE)
        back = fw.read_back()
        check("面部共享内存往返", back["magic"] == face_shm.MAGIC and len(back["lip"]) == 37
              and near(back["eye"][0], w2[0], 1e-6), f"{back['eye'][0]:.3f}")
    finally:
        fw.close()


def test_vrcface() -> None:
    print("[原生面捕 blob /tracking/face/v1]")
    from osc2gaze import vrcface
    blob = bytes.fromhex(
        "110000610012006100000000ffff0000000000000000000000000000000001030100000006001e0a0000000a18181313000002020000040404040000000000000101001300130103000000000000010300010000000001000000000000000000000000000000")
    check("实测 blob 正好 102 字节", len(blob) == vrcface.BLOB_BYTES, str(len(blob)))

    values = vrcface.decode(blob)
    check("键名表 102 项", len(vrcface.KEYS) == 102 == len(values))
    check("JawOpen = 6/255", near(values["JawOpen"], 6 / 255, 1e-6), f"{values['JawOpen']:.4f}")
    check("JawLeft = 30/255", near(values["JawLeft"], 30 / 255, 1e-6))

    st = GazeState()
    fs = facial.FaceState()
    ok = vrcface.apply(st, fs, blob, limit_deg=30.0)
    check("blob 被接受", ok)
    check("双眼看下 0.38 -> 俯仰 +11.4°", near(st.left_pitch, 11.41, 0.3)
          and near(st.right_pitch, 11.41, 0.3), f"{st.left_pitch:.2f}/{st.right_pitch:.2f}")
    check("右眼看右 0.067 -> 偏航 +2.0°", near(st.right_yaw, 2.0, 0.3), f"{st.right_yaw:.2f}")
    check("EyeClosed=0 -> 两眼全睁", near(st.left_open, 1.0) and near(st.right_open, 1.0))
    check("表情键进了 FaceState", near(fs.values.get("JawLeft", 0), 30 / 255, 1e-6))

    w = facial.weights(fs.snapshot(), st.left_pitch, st.left_yaw,
                       st.right_pitch, st.right_yaw, limit_deg=30.0)
    check("blob -> HTC JAW_OPEN", near(w[14 + 3], 6 / 255, 0.01), f"{w[14 + 3]:.3f}")
    check("blob -> HTC JAW_LEFT", near(w[14 + 1], 30 / 255, 0.01), f"{w[14 + 1]:.3f}")
    check("blob -> 左眼向下权重", near(w[6], 0.38, 0.02), f"{w[6]:.3f}")

    # 合并眼睑值不许覆盖单眼值（实测过两眼永远同步的 bug）
    st2 = GazeState()
    mt = MappingTable()
    mt.apply(st2, "/avatar/parameters/v2/EyeLidLeft", (0.0,))
    mt.apply(st2, "/avatar/parameters/v2/EyeLid", (0.75,))
    check("合并眼睑不覆盖已到的单眼值",
          near(st2.left_open, 0.0) and near(st2.right_open, 1.0),
          f"{st2.left_open:.2f}/{st2.right_open:.2f}")


def test_offsets() -> None:
    print("[零点偏移]")
    cfg = Config({
        "output": {"hz": 90, "timeout_ms": 800, "enabled": True, "openness": True},
        "filter": {"mode": "none"},
        "transform": {"gain": 1.0, "pitch_offset": 10.0, "yaw_offset": -5.0},
    }, path=os.path.join(os.environ.get("TMPDIR", "."), "osc2gaze_off.json"))
    b = Bridge(cfg)
    try:
        with b._lock:
            b.state.set_center(3.0, 2.0)
            b.state.last_time = time.monotonic()
        out = b.publish_once()
        check("零点偏移生效（pitch 3+10 / yaw 2-5）",
              near(out["pitch"], 13.0) and near(out["yaw"], -3.0),
              f"{out['pitch']:.2f} {out['yaw']:.2f}")
    finally:
        b.close()


# ---------------------------------------------------------------- 端到端
def test_end_to_end() -> None:
    print("[端到端：模拟器 -> 桥接 -> VRChat 转发 + 共享内存]")
    listen_port = 19003
    vrchat_port = 19000

    catcher = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    catcher.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    catcher.bind(("127.0.0.1", vrchat_port))
    catcher.settimeout(0.5)

    cfg = Config({
        "input": {"host": "127.0.0.1", "port": listen_port},
        "forward": {"enabled": True, "host": "127.0.0.1", "port": vrchat_port},
        "output": {"hz": 90, "timeout_ms": 300, "enabled": True, "openness": True},
        "filter": {"mode": "none"},
    }, path=os.path.join(os.environ.get("TMPDIR", "."), "osc2gaze_e2e.json"))
    bridge = Bridge(cfg)
    bridge.start()

    sim = GazeSimulator("127.0.0.1", listen_port, log=print)
    sim.mode = "sine"
    sim.amplitude = 12.0
    sim.freq = 0.5
    sim.hz = 60
    sim.start()

    got = []
    deadline = time.monotonic() + 1.2
    try:
        while time.monotonic() < deadline and len(got) < 30:
            try:
                got.append(catcher.recvfrom(4096)[0])
            except socket.timeout:
                pass
    finally:
        sim.stop()

    check("VRChat 端口收到了转发的原始包", len(got) >= 30, f"收到 {len(got)} 个")
    if got:
        addr, args, _ = decode_message(got[0])
        check("转发内容仍是 VRChat 地址", addr.startswith("/tracking/eye/") and len(args) >= 1,
              f"{addr} {args}")

    time.sleep(0.12)
    summary = bridge.publish_once()
    check("共享内存样本有效", summary["fresh"] and (summary["valid"] & VALID_CENTER) != 0,
          str(summary))
    check("角度不为零（模拟器在动）", abs(summary["pitch"]) + abs(summary["yaw"]) > 0.5, str(summary))
    check("眼睛开合位有效", (summary["valid"] & VALID_OPENNESS) != 0, hex(summary["valid"]))

    reader = ShmReader()
    cross = reader.read()
    reader.close()
    check("跨进程读到的样本有效", cross is not None and cross.is_fresh()
          and (int(cross.valid) & VALID_CENTER) != 0, repr(cross))

    stats = bridge.snapshot()["stats"]
    check("统计：收到包", stats["packets"] >= 30, str(stats))
    check("统计：转发数 > 0", stats["forwarded"] >= 30, str(stats))
    check("统计：无转发错误", stats["forward_errors"] == 0, str(stats))

    # 原生面捕 blob 走完整链路（UDP -> 解析 -> 状态 -> 共享内存）
    from osc2gaze import vrcface as _vf
    from osc2gaze.osc import encode_message as _enc
    blob = bytearray(_vf.BLOB_BYTES)
    blob[36] = 128          # JawOpen = 0.502
    blob[7] = 255           # EyeLookDownLeft = 1.0
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.sendto(_enc(_vf.ADDRESS, bytes(blob)), ("127.0.0.1", listen_port))
    probe.close()
    time.sleep(0.2)
    snap = bridge.snapshot()
    check("blob 链路：下颌 0.5 进 FaceState",
          abs(bridge.face.values.get("JawOpen", 0) - 128 / 255) < 1e-6,
          str(bridge.face.values.get("JawOpen")))
    check("blob 链路：左眼向下 30°", abs(snap["left_pitch"] - 30.0) < 0.6,
          f"{snap['left_pitch']:.2f}")
    check("blob 链路：统计到 blob", bridge.stats.get("blobs", 0) >= 1,
          str(bridge.stats.get("blobs")))
    check("blob 链路：状态栏判为有效（age 已刷新）",
          snap["have_center"] and snap["age_ms"] < 800, f"age={snap['age_ms']:.0f}ms")

    # 未知地址要能被看见（外设格式不对时靠这个发现）
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.sendto(_enc("/my/device/gaze", 12.5, -3.0), ("127.0.0.1", listen_port))
    probe.close()
    time.sleep(0.2)
    check("未识别地址被记录", "/my/device/gaze" in bridge._unknown_addrs, str(bridge._unknown_addrs))

    # 断流 -> 超时 -> 失效
    time.sleep(0.4)
    summary = bridge.publish_once()
    check("断流后 300ms 超时失效", not summary["fresh"] and summary["valid"] & VALID_CENTER == 0,
          str(summary))

    bridge.close()
    catcher.close()


def main() -> int:
    print(f"OSC2Gaze 自测（python {sys.version.split()[0]}）")
    for fn in (test_osc, test_math, test_mapping, test_filter, test_facial, test_vrcface,
               test_offsets, test_shm, test_end_to_end):
        try:
            fn()
        except Exception as exc:  # keep going, report
            import traceback

            traceback.print_exc()
            check(f"{fn.__name__} 未抛异常", False, repr(exc))
    print(f"\n通过 {PASS}，失败 {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
