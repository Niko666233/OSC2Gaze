/* ============================================================================
 *  OSC2Gaze 本地联调用「假 OpenXR 运行时」(stub runtime)
 *
 *  用途：不需要头显、不需要 SteamVR，就能把真实的 Khronos loader + 我们的
 *  API 层 + 一个照抄 XR_EXT_eye_gaze_interaction 用法的测试程序串起来，
 *  看清 layer 到底有没有拦到 createActionSpace / locateSpace，以及运行时
 *  返回错误时是什么表现。
 *
 *  行为可用环境变量切换：
 *    XRSTUB_CREATE_SPACE_FAIL=1   -> xrCreateActionSpace 返回 XR_ERROR_ACTION_TYPE_MISMATCH
 *    XRSTUB_LOG=路径              -> 把每个被调用的函数写进文件
 * ==========================================================================*/
#include <windows.h>

#define XR_USE_PLATFORM_WIN32 1

#include <openxr/openxr.h>
#include <openxr/openxr_platform.h>
#include <openxr/openxr_loader_negotiation.h>

#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

namespace {

std::mutex g_mutex;
std::unordered_map<std::string, XrPath> g_paths;
std::vector<std::string> g_pathNames;
XrPath g_nextPath = 1;

FILE* g_log = nullptr;
std::mutex g_logMutex;

void StubLog(const char* fmt, ...)
{
    std::lock_guard<std::mutex> guard(g_logMutex);
    if (!g_log) {
        const char* p = getenv("XRSTUB_LOG");
        if (!p) return;
        fopen_s(&g_log, p, "w");
        if (!g_log) return;
    }
    va_list args;
    va_start(args, fmt);
    vfprintf(g_log, fmt, args);
    va_end(args);
    fputc('\n', g_log);
    fflush(g_log);
}

bool EnvOn(const char* name)
{
    char buf[16] = {};
    size_t len = 0;
    if (getenv_s(&len, buf, sizeof(buf), name) != 0 || len == 0) return false;
    return buf[0] == '1';
}

/* ---- 每个被 layer / 应用调用的入口 ---------------------------------- */

XrResult XRAPI_CALL StubCreateInstance(const XrInstanceCreateInfo* info, XrInstance* instance)
{
    StubLog("runtime: xrCreateInstance app=%s extCount=%u",
            info ? info->applicationInfo.applicationName : "?",
            info ? info->enabledExtensionCount : 0);
    for (uint32_t i = 0; info && i < info->enabledExtensionCount; ++i) {
        StubLog("  enabled ext: %s", info->enabledExtensionNames[i]);
    }
    if (!instance) return XR_ERROR_VALIDATION_FAILURE;
    *instance = (XrInstance)(uintptr_t)0x1001;
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubDestroyInstance(XrInstance) { return XR_SUCCESS; }

XrResult XRAPI_CALL StubGetSystem(XrInstance, XrFormFactor, XrSystemId* systemId)
{
    StubLog("runtime: xrGetSystem");
    if (!systemId) return XR_ERROR_VALIDATION_FAILURE;
    *systemId = (XrSystemId)1;
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubGetSystemProperties(XrInstance, XrSystemId, XrSystemProperties* props)
{
    StubLog("runtime: xrGetSystemProperties (chain=%p)", props ? props->next : nullptr);
    if (!props) return XR_ERROR_VALIDATION_FAILURE;
    props->vendorId = 0x1234;
    strncpy_s(props->systemName, "OSC2Gaze Stub HMD", _TRUNCATE);
    props->graphicsProperties.maxSwapchainImageWidth = 1024;
    props->graphicsProperties.maxSwapchainImageHeight = 1024;
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubCreateSession(XrInstance, const XrSessionCreateInfo*, XrSession* session)
{
    StubLog("runtime: xrCreateSession");
    if (!session) return XR_ERROR_VALIDATION_FAILURE;
    *session = (XrSession)(uintptr_t)0x2002;
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubDestroySession(XrSession)
{
    StubLog("runtime: xrDestroySession");
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubCreateActionSet(XrInstance, const XrActionSetCreateInfo*, XrActionSet* set)
{
    StubLog("runtime: xrCreateActionSet");
    if (!set) return XR_ERROR_VALIDATION_FAILURE;
    *set = (XrActionSet)(uintptr_t)0x3003;
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubDestroyActionSet(XrActionSet) { return XR_SUCCESS; }

XrResult XRAPI_CALL StubCreateAction(XrActionSet, const XrActionCreateInfo* info, XrAction* action)
{
    StubLog("runtime: xrCreateAction name=%s type=%d paths=%u",
            info ? info->actionName : "?", info ? (int)info->actionType : -1,
            info ? info->countSubactionPaths : 0);
    if (!action) return XR_ERROR_VALIDATION_FAILURE;
    *action = (XrAction)(uintptr_t)(0x4004 + (uintptr_t)g_pathNames.size());
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubDestroyAction(XrAction) { return XR_SUCCESS; }

XrResult XRAPI_CALL StubSuggestBindings(XrInstance, const XrInteractionProfileSuggestedBinding* b)
{
    StubLog("runtime: xrSuggestInteractionProfileBindings profile=%llu count=%u",
            (unsigned long long)(b ? b->interactionProfile : 0),
            b ? b->countSuggestedBindings : 0);
    /* 真实运行时（SteamVR 等）对未知 profile 可能报错；这里默认成功，
     * 用 XRSTUB_SUGGEST_FAIL=1 可模拟拒绝。 */
    return EnvOn("XRSTUB_SUGGEST_FAIL") ? XR_ERROR_PATH_UNSUPPORTED : XR_SUCCESS;
}

XrResult XRAPI_CALL StubAttachSessionActionSets(XrSession, const XrSessionActionSetsAttachInfo* info)
{
    StubLog("runtime: xrAttachSessionActionSets sets=%u",
            info ? info->countActionSets : 0);
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubCreateActionSpace(XrSession, const XrActionSpaceCreateInfo* info,
                                          XrSpace* space)
{
    StubLog("runtime: xrCreateActionSpace action=%p", info ? (void*)(uintptr_t)info->action : nullptr);
    if (EnvOn("XRSTUB_CREATE_SPACE_FAIL")) return XR_ERROR_ACTION_TYPE_MISMATCH;
    if (!space) return XR_ERROR_VALIDATION_FAILURE;
    *space = (XrSpace)(uintptr_t)0x5005;
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubCreateReferenceSpace(XrSession, const XrReferenceSpaceCreateInfo* info,
                                             XrSpace* space)
{
    /* 不同类型给不同句柄，方便测试判断 layer 有没有拿 VIEW 空间做合成 */
    uintptr_t handle = 0x6006;
    if (info != nullptr) {
        switch (info->referenceSpaceType) {
        case XR_REFERENCE_SPACE_TYPE_VIEW: handle = 0x6006; break;
        case XR_REFERENCE_SPACE_TYPE_LOCAL: handle = 0x6007; break;
        case XR_REFERENCE_SPACE_TYPE_STAGE: handle = 0x6008; break;
        default: handle = 0x6009; break;
        }
    }
    StubLog("runtime: xrCreateReferenceSpace type=%d -> %p",
            info ? (int)info->referenceSpaceType : -1, (void*)handle);
    if (!space) return XR_ERROR_VALIDATION_FAILURE;
    *space = (XrSpace)(uintptr_t)handle;
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubDestroySpace(XrSpace)
{
    StubLog("runtime: xrDestroySpace");
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubLocateSpace(XrSpace space, XrSpace baseSpace, XrTime, XrSpaceLocation* loc)
{
    StubLog("runtime: xrLocateSpace space=%p base=%p", (void*)(uintptr_t)space,
            (void*)(uintptr_t)baseSpace);
    if (!loc) return XR_ERROR_VALIDATION_FAILURE;
    loc->locationFlags = 0; /* 运行时自己不知道眼追 -> 未跟踪 */

    /* 模拟「头显相对 LOCAL 空间转了 +90° 偏航」，让测试能验证 layer 的坐标合成：
     * ViewInLocal = Ry(+90°)，于是 head-local 注视（单位姿态）在 LOCAL 里应是 Ry(-90°)。 */
    if ((uintptr_t)space == 0x6007 && (uintptr_t)baseSpace == 0x6006) {
        const float half = 0.7853981633974483f; /* 45° */
        loc->pose.position = {0.0f, 0.0f, 0.0f};
        loc->pose.orientation = {0.0f, sinf(half), 0.0f, cosf(half)};
        loc->locationFlags = XR_SPACE_LOCATION_POSITION_VALID_BIT |
                             XR_SPACE_LOCATION_POSITION_TRACKED_BIT |
                             XR_SPACE_LOCATION_ORIENTATION_VALID_BIT |
                             XR_SPACE_LOCATION_ORIENTATION_TRACKED_BIT;
        StubLog("runtime:   (view-in-local = yaw +90deg)");
    }
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubGetActionStatePose(XrSession, const XrActionStateGetInfo*,
                                           XrActionStatePose* state)
{
    StubLog("runtime: xrGetActionStatePose");
    if (!state) return XR_ERROR_VALIDATION_FAILURE;
    state->isActive = XR_FALSE;
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubStringToPath(XrInstance, const char* path, XrPath* out)
{
    if (!path || !out) return XR_ERROR_VALIDATION_FAILURE;
    std::lock_guard<std::mutex> guard(g_mutex);
    auto it = g_paths.find(path);
    if (it == g_paths.end()) {
        it = g_paths.emplace(path, g_nextPath++).first;
        g_pathNames.push_back(path);
    }
    *out = it->second;
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubEnumerateExtensions(const char* layerName, uint32_t capacity,
                                            uint32_t* count, XrExtensionProperties* props)
{
    static const char* kExts[] = {"XR_KHR_D3D11_enable"};
    const uint32_t total = layerName ? 0u : (uint32_t)(sizeof(kExts) / sizeof(kExts[0]));
    if (!count) return XR_ERROR_VALIDATION_FAILURE;
    if (layerName) {
        *count = 0;
        return XR_SUCCESS;
    }
    StubLog("runtime: xrEnumerateInstanceExtensionProperties cap=%u", capacity);
    if (capacity == 0) {
        *count = total;
        return XR_SUCCESS;
    }
    if (capacity < total) {
        *count = total;
        return XR_ERROR_SIZE_INSUFFICIENT;
    }
    for (uint32_t i = 0; i < total; ++i) {
        props[i].extensionVersion = 1;
        strncpy_s(props[i].extensionName, kExts[i], _TRUNCATE);
    }
    *count = total;
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubResultToString(XrResult, char buffer[XR_MAX_RESULT_STRING_SIZE])
{
    if (buffer) strcpy_s(buffer, XR_MAX_RESULT_STRING_SIZE, "stub");
    return XR_SUCCESS;
}

XrResult XRAPI_CALL StubGipa(XrInstance instance, const char* name, PFN_xrVoidFunction* fn)
{
    if (!name || !fn) return XR_ERROR_VALIDATION_FAILURE;
    *fn = nullptr;
    struct Entry { const char* name; PFN_xrVoidFunction fn; };
    const Entry table[] = {
        {"xrGetInstanceProcAddr", (PFN_xrVoidFunction)&StubGipa},
        {"xrCreateInstance", (PFN_xrVoidFunction)&StubCreateInstance},
        {"xrDestroyInstance", (PFN_xrVoidFunction)&StubDestroyInstance},
        {"xrGetSystem", (PFN_xrVoidFunction)&StubGetSystem},
        {"xrGetSystemProperties", (PFN_xrVoidFunction)&StubGetSystemProperties},
        {"xrEnumerateInstanceExtensionProperties",
         (PFN_xrVoidFunction)&StubEnumerateExtensions},
        {"xrCreateSession", (PFN_xrVoidFunction)&StubCreateSession},
        {"xrDestroySession", (PFN_xrVoidFunction)&StubDestroySession},
        {"xrCreateActionSet", (PFN_xrVoidFunction)&StubCreateActionSet},
        {"xrDestroyActionSet", (PFN_xrVoidFunction)&StubDestroyActionSet},
        {"xrCreateAction", (PFN_xrVoidFunction)&StubCreateAction},
        {"xrDestroyAction", (PFN_xrVoidFunction)&StubDestroyAction},
        {"xrSuggestInteractionProfileBindings", (PFN_xrVoidFunction)&StubSuggestBindings},
        {"xrAttachSessionActionSets", (PFN_xrVoidFunction)&StubAttachSessionActionSets},
        {"xrCreateActionSpace", (PFN_xrVoidFunction)&StubCreateActionSpace},
        {"xrCreateReferenceSpace", (PFN_xrVoidFunction)&StubCreateReferenceSpace},
        {"xrDestroySpace", (PFN_xrVoidFunction)&StubDestroySpace},
        {"xrLocateSpace", (PFN_xrVoidFunction)&StubLocateSpace},
        {"xrGetActionStatePose", (PFN_xrVoidFunction)&StubGetActionStatePose},
        {"xrStringToPath", (PFN_xrVoidFunction)&StubStringToPath},
        {"xrResultToString", (PFN_xrVoidFunction)&StubResultToString},
    };
    (void)instance;
    for (const Entry& e : table) {
        if (strcmp(name, e.name) == 0) {
            *fn = e.fn;
            return XR_SUCCESS;
        }
    }
    return XR_ERROR_FUNCTION_UNSUPPORTED;
}

} // namespace

extern "C" __declspec(dllexport) XrResult XRAPI_CALL
xrNegotiateLoaderRuntimeInterface(const XrNegotiateLoaderInfo* loaderInfo,
                                  XrNegotiateRuntimeRequest* request)
{
    StubLog("runtime: xrNegotiateLoaderRuntimeInterface");
    if (!loaderInfo || !request) return XR_ERROR_INITIALIZATION_FAILED;
    request->runtimeInterfaceVersion = 1;
    request->runtimeApiVersion = XR_MAKE_VERSION(1, 0, 26);
    request->getInstanceProcAddr = &StubGipa;
    return XR_SUCCESS;
}

BOOL APIENTRY DllMain(HMODULE, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH) {
        /* 让 stub 在进程里也能主动记日志 */
        (void)getenv("XRSTUB_LOG");
    }
    return TRUE;
}
