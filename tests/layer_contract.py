"""OpenXR API 层 ABI 契约测试（不需要 VR 运行时、不需要头显）。

用 ctypes 模拟 loader，走一遍真实的协商流程：

    1. xrNegotiateLoaderApiLayerInterface   —— 导出符号、结构体版本、回调齐全
    2. getInstanceProcAddr(NULL, "xrEnumerateInstanceExtensionProperties")
    3. 查询本层声明的扩展 -> 必须只有 XR_EXT_eye_gaze_interaction
    4. 查询别的层名 -> 必须返回 0 条（不抢别人的名额）
    5. createApiLayerInstance 收到畸形结构 -> 必须返回校验错误而不是崩溃

    python tests/layer_contract.py
"""

from __future__ import annotations

import ctypes
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DLL = os.path.join(ROOT, "openxr_layer", "bin", "OSC2GazeLayer.dll")

XR_SUCCESS = 0
XR_ERROR_VALIDATION_FAILURE = -1
XR_LOADER_INTERFACE_STRUCT_LOADER_INFO = 1
XR_LOADER_INTERFACE_STRUCT_API_LAYER_REQUEST = 2
XR_MAX_EXTENSION_NAME_SIZE = 128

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


class LoaderInfo(ctypes.Structure):
    _fields_ = [
        ("structType", ctypes.c_int),
        ("structVersion", ctypes.c_uint32),
        ("structSize", ctypes.c_size_t),
        ("minInterfaceVersion", ctypes.c_uint32),
        ("maxInterfaceVersion", ctypes.c_uint32),
        ("minApiVersion", ctypes.c_uint64),
        ("maxApiVersion", ctypes.c_uint64),
    ]


class LayerRequest(ctypes.Structure):
    _fields_ = [
        ("structType", ctypes.c_int),
        ("structVersion", ctypes.c_uint32),
        ("structSize", ctypes.c_size_t),
        ("layerInterfaceVersion", ctypes.c_uint32),
        ("layerApiVersion", ctypes.c_uint64),
        ("getInstanceProcAddr", ctypes.c_void_p),
        ("createApiLayerInstance", ctypes.c_void_p),
    ]


class ExtensionProperties(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("next", ctypes.c_void_p),
        ("extensionName", ctypes.c_char * XR_MAX_EXTENSION_NAME_SIZE),
        ("extensionVersion", ctypes.c_uint32),
    ]


class ApiLayerNextInfo(ctypes.Structure):
    pass


ApiLayerNextInfo._fields_ = [
    ("structType", ctypes.c_int),
    ("structVersion", ctypes.c_uint32),
    ("structSize", ctypes.c_size_t),
    ("layerName", ctypes.c_char * 256),
    ("nextGetInstanceProcAddr", ctypes.c_void_p),
    ("nextCreateApiLayerInstance", ctypes.c_void_p),
    ("next", ctypes.POINTER(ApiLayerNextInfo)),
]


def main() -> int:
    print("OpenXR 层 ABI 契约测试")
    if not os.path.isfile(DLL):
        print(f"  跳过：{DLL} 不存在（先跑 openxr_layer/build.bat）")
        return 1

    dll = ctypes.WinDLL(DLL)
    negotiate = dll.xrNegotiateLoaderApiLayerInterface
    negotiate.argtypes = [ctypes.POINTER(LoaderInfo), ctypes.c_char_p, ctypes.POINTER(LayerRequest)]
    negotiate.restype = ctypes.c_int

    loader = LoaderInfo(
        structType=XR_LOADER_INTERFACE_STRUCT_LOADER_INFO,
        structVersion=1,
        structSize=ctypes.sizeof(LoaderInfo),
        minInterfaceVersion=1,
        maxInterfaceVersion=1,
        minApiVersion=(1 << 48) | (0 << 32) | 26,   # XR_MAKE_VERSION(1,0,26)
        maxApiVersion=(1 << 48) | (0 << 32) | 26,
    )
    request = LayerRequest()
    request.structType = XR_LOADER_INTERFACE_STRUCT_API_LAYER_REQUEST
    request.structVersion = 1
    request.structSize = ctypes.sizeof(LayerRequest)

    res = negotiate(ctypes.byref(loader), b"XR_APILAYER_OSC2Gaze", ctypes.byref(request))
    check("xrNegotiateLoaderApiLayerInterface 返回 XR_SUCCESS", res == XR_SUCCESS, f"res={res}")
    check("层接口版本 = 1", request.layerInterfaceVersion == 1, str(request.layerInterfaceVersion))
    check("layerApiVersion 已填", request.layerApiVersion != 0, hex(request.layerApiVersion or 0))
    check("getInstanceProcAddr 非空", bool(request.getInstanceProcAddr))
    check("createApiLayerInstance 非空", bool(request.createApiLayerInstance))
    if res != XR_SUCCESS:
        print("\n协商失败，后面的用例没有意义")
        return 1

    gipa_t = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_char_p,
                                ctypes.POINTER(ctypes.c_void_p))
    gipa = ctypes.cast(request.getInstanceProcAddr, gipa_t)

    fn = ctypes.c_void_p()
    r = gipa(None, b"xrEnumerateInstanceExtensionProperties", ctypes.byref(fn))
    check("全局取 xrEnumerateInstanceExtensionProperties", r == XR_SUCCESS and bool(fn.value),
          f"res={r} fn={fn.value}")

    unknown = ctypes.c_void_p()
    r = gipa(None, b"xrTotallyMadeUpFunction", ctypes.byref(unknown))
    check("未知全局函数返回 FUNCTION_UNSUPPORTED（不是崩溃）", r == -7 and not unknown.value,
          f"res={r}")

    if fn.value:
        enum_t = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32,
                                    ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ExtensionProperties))
        enum = ctypes.cast(fn, enum_t)

        count = ctypes.c_uint32(0)
        r = enum(b"XR_APILAYER_OSC2Gaze", 0, ctypes.byref(count), None)
        check("按层名查询返回 2 条扩展（眼追 + 面部）", r == XR_SUCCESS and count.value == 2,
              f"res={r} count={count.value}")

        if count.value == 2:
            props = (ExtensionProperties * 2)()
            r = enum(b"XR_APILAYER_OSC2Gaze", 2, ctypes.byref(count), props)
            names = [props[i].extensionName.decode("ascii", "replace") for i in range(2)]
            check("扩展名含 XR_EXT_eye_gaze_interaction",
                  "XR_EXT_eye_gaze_interaction" in names, str(names))
            check("扩展名含 XR_HTC_facial_tracking",
                  "XR_HTC_facial_tracking" in names, str(names))
            check("扩展版本都 >= 1",
                  all(props[i].extensionVersion >= 1 for i in range(2)),
                  str([props[i].extensionVersion for i in range(2)]))

        count = ctypes.c_uint32(99)
        r = enum(b"XR_APILAYER_SOMEONE_ELSE", 0, ctypes.byref(count), None)
        check("查询别人的层名返回 0 条", r == XR_SUCCESS and count.value == 0,
              f"res={r} count={count.value}")

    # 畸形 createApiLayerInstance 必须被拒绝而不是崩
    create = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                                ctypes.POINTER(ctypes.c_void_p))
    create_fn = ctypes.cast(request.createApiLayerInstance, create)
    handle = ctypes.c_void_p()
    r = create_fn(None, None, ctypes.byref(handle))
    check("createApiLayerInstance(NULL) 返回校验错误", r == XR_ERROR_VALIDATION_FAILURE, f"res={r}")

    print(f"\n通过 {PASS}，失败 {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
