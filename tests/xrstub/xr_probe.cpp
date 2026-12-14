/* ============================================================================
 *  xr_probe - 照抄 XR_EXT_eye_gaze_interaction 标准用法的极小 OpenXR 程序
 *
 *  它不是给用户用的，是给 OSC2Gaze 的 layer 做本地联调用的：
 *  和微软 EyeGazeInteractionUwp 样例一样的调用顺序
 *  （CreateActionSet -> CreateAction -> SuggestInteractionProfileBindings ->
 *    CreateActionSpace -> 每帧 GetActionStatePose + LocateSpace），
 *  把每一步的 XrResult 与 locationFlags 都打出来。
 *
 *  配合 tests/xrstub 的假运行时使用：
 *    set XR_RUNTIME_JSON=<...>\tests\xrstub\xrstub.json
 *    xr_probe.exe
 * ==========================================================================*/
#include <windows.h>
#include <d3d11.h>

#define XR_USE_PLATFORM_WIN32 1
#define XR_USE_GRAPHICS_API_D3D11 1

#include <openxr/openxr.h>
#include <openxr/openxr_platform.h>

#include <cstdio>
#include <cstring>

#pragma comment(lib, "d3d11.lib")

namespace {

const char* ResultName(XrResult r)
{
    switch (r) {
    case XR_SUCCESS: return "XR_SUCCESS";
    case XR_ERROR_VALIDATION_FAILURE: return "XR_ERROR_VALIDATION_FAILURE";
    case XR_ERROR_RUNTIME_FAILURE: return "XR_ERROR_RUNTIME_FAILURE";
    case XR_ERROR_HANDLE_INVALID: return "XR_ERROR_HANDLE_INVALID";
    case XR_ERROR_FUNCTION_UNSUPPORTED: return "XR_ERROR_FUNCTION_UNSUPPORTED";
    case XR_ERROR_EXTENSION_NOT_PRESENT: return "XR_ERROR_EXTENSION_NOT_PRESENT";
    case XR_ERROR_ACTION_TYPE_MISMATCH: return "XR_ERROR_ACTION_TYPE_MISMATCH";
    case XR_ERROR_PATH_UNSUPPORTED: return "XR_ERROR_PATH_UNSUPPORTED";
    case XR_ERROR_SESSION_NOT_RUNNING: return "XR_ERROR_SESSION_NOT_RUNNING";
    case XR_ERROR_SIZE_INSUFFICIENT: return "XR_ERROR_SIZE_INSUFFICIENT";
    default: return "(other)";
    }
}

#define SHOW(call)                                                                    \
    do {                                                                              \
        const XrResult _r = (call);                                                   \
        printf("  %-52s -> %d %s\n", #call, (int)_r, ResultName(_r));                 \
        if (XR_FAILED(_r)) { printf("  !! 失败，后续步骤可能无意义\n"); }             \
    } while (0)

PFN_xrGetInstanceProcAddr g_gipa = nullptr;

template <typename T>
bool GetFn(XrInstance instance, const char* name, T* out)
{
    PFN_xrVoidFunction fn = nullptr;
    if (XR_FAILED(g_gipa(instance, name, &fn)) || !fn) {
        printf("  [warn] 取不到 %s\n", name);
        return false;
    }
    *out = reinterpret_cast<T>(fn);
    return true;
}

} // namespace

int main(int argc, char** argv)
{
    /* 1) 载入 Khronos loader（默认用 SteamVR 自带的那个） */
    const char* loaderPath = argc > 1 ? argv[1]
                                      : "C:\\Program Files (x86)\\Steam\\steamapps\\common\\SteamVR\\bin\\win64\\openxr_loader.dll";
    HMODULE loader = LoadLibraryA(loaderPath);
    if (!loader) {
        printf("载入 loader 失败：%s (err=%lu)\n", loaderPath, GetLastError());
        return 2;
    }
    auto loaderGipa = reinterpret_cast<PFN_xrGetInstanceProcAddr>(
        GetProcAddress(loader, "xrGetInstanceProcAddr"));
    if (!loaderGipa) {
        printf("loader 没有 xrGetInstanceProcAddr 导出\n");
        return 2;
    }
    g_gipa = loaderGipa;

    PFN_xrCreateInstance createInstance = nullptr;
    PFN_xrEnumerateInstanceExtensionProperties enumExt = nullptr;
    if (!GetFn(XR_NULL_HANDLE, "xrCreateInstance", &createInstance) ||
        !GetFn(XR_NULL_HANDLE, "xrEnumerateInstanceExtensionProperties", &enumExt)) {
        return 3;
    }

    /* 2) 看扩展列表里有没有眼追（应该由 layer 清单提供） */
    uint32_t extCount = 0;
    enumExt(nullptr, 0, &extCount, nullptr);
    printf("扩展总数：%u\n", extCount);
    bool hasGazeExt = false;
    if (extCount) {
        XrExtensionProperties* props = new XrExtensionProperties[extCount];
        for (uint32_t i = 0; i < extCount; ++i) {
            props[i].type = XR_TYPE_EXTENSION_PROPERTIES;
            props[i].next = nullptr;
        }
        if (XR_SUCCEEDED(enumExt(nullptr, extCount, &extCount, props))) {
            for (uint32_t i = 0; i < extCount; ++i) {
                const bool gaze = strcmp(props[i].extensionName,
                                         XR_EXT_EYE_GAZE_INTERACTION_EXTENSION_NAME) == 0;
                if (gaze) hasGazeExt = true;
                printf("  ext: %-45s v%u%s\n", props[i].extensionName, props[i].extensionVersion,
                       gaze ? "   <== 眼追" : "");
            }
        }
        delete[] props;
    }
    printf("XR_EXT_eye_gaze_interaction 可用：%s\n", hasGazeExt ? "是" : "否");

    /* 3) 建实例，启用眼追 + D3D11 */
    const char* exts[2] = {XR_EXT_EYE_GAZE_INTERACTION_EXTENSION_NAME,
                           XR_KHR_D3D11_ENABLE_EXTENSION_NAME};
    uint32_t extCountToEnable = hasGazeExt ? 2u : 1u;
    if (!hasGazeExt) exts[0] = XR_KHR_D3D11_ENABLE_EXTENSION_NAME;

    XrInstanceCreateInfo ci{XR_TYPE_INSTANCE_CREATE_INFO};
    strcpy_s(ci.applicationInfo.applicationName, "OSC2GazeProbe");
    ci.applicationInfo.applicationVersion = 1;
    ci.applicationInfo.apiVersion = XR_MAKE_VERSION(1, 0, 26);
    ci.enabledExtensionCount = extCountToEnable;
    ci.enabledExtensionNames = exts;

    XrInstance instance = XR_NULL_HANDLE;
    printf("\n[实例]\n");
    SHOW(createInstance(&ci, &instance));
    if (instance == XR_NULL_HANDLE) return 3;

    PFN_xrDestroyInstance destroyInstance = nullptr;
    PFN_xrGetSystem getSystem = nullptr;
    PFN_xrGetSystemProperties getSystemProperties = nullptr;
    PFN_xrCreateSession createSession = nullptr;
    PFN_xrCreateActionSet createActionSet = nullptr;
    PFN_xrCreateAction createAction = nullptr;
    PFN_xrSuggestInteractionProfileBindings suggestBindings = nullptr;
    PFN_xrAttachSessionActionSets attachSets = nullptr;
    PFN_xrCreateActionSpace createActionSpace = nullptr;
    PFN_xrCreateReferenceSpace createReferenceSpace = nullptr;
    PFN_xrDestroySpace destroySpace = nullptr;
    PFN_xrLocateSpace locateSpace = nullptr;
    PFN_xrGetActionStatePose getActionStatePose = nullptr;
    PFN_xrStringToPath stringToPath = nullptr;
    PFN_xrGetCurrentInteractionProfile getCurrentProfile = nullptr;
    PFN_xrDestroySession destroySession = nullptr;

    GetFn(instance, "xrDestroyInstance", &destroyInstance);
    GetFn(instance, "xrGetSystem", &getSystem);
    GetFn(instance, "xrGetSystemProperties", &getSystemProperties);
    GetFn(instance, "xrCreateSession", &createSession);
    GetFn(instance, "xrDestroySession", &destroySession);
    GetFn(instance, "xrCreateActionSet", &createActionSet);
    GetFn(instance, "xrCreateAction", &createAction);
    GetFn(instance, "xrSuggestInteractionProfileBindings", &suggestBindings);
    GetFn(instance, "xrAttachSessionActionSets", &attachSets);
    GetFn(instance, "xrCreateActionSpace", &createActionSpace);
    GetFn(instance, "xrCreateReferenceSpace", &createReferenceSpace);
    GetFn(instance, "xrDestroySpace", &destroySpace);
    GetFn(instance, "xrLocateSpace", &locateSpace);
    GetFn(instance, "xrGetActionStatePose", &getActionStatePose);
    GetFn(instance, "xrStringToPath", &stringToPath);
    GetFn(instance, "xrGetCurrentInteractionProfile", &getCurrentProfile);

    /* 4) 系统属性 + 眼追属性 */
    printf("\n[系统]\n");
    XrSystemId systemId = XR_NULL_SYSTEM_ID;
    XrSystemGetInfo systemInfo{XR_TYPE_SYSTEM_GET_INFO};
    systemInfo.formFactor = XR_FORM_FACTOR_HEAD_MOUNTED_DISPLAY;
    SHOW(getSystem(instance, &systemInfo, &systemId));

    XrSystemEyeGazeInteractionPropertiesEXT gazeProps{
        XR_TYPE_SYSTEM_EYE_GAZE_INTERACTION_PROPERTIES_EXT};
    XrSystemProperties sysProps{XR_TYPE_SYSTEM_PROPERTIES};
    sysProps.next = &gazeProps;
    SHOW(getSystemProperties(instance, systemId, &sysProps));
    printf("  supportsEyeGazeInteraction = %d\n", gazeProps.supportsEyeGazeInteraction);

    /* 5) D3D11 + session */
    printf("\n[会话]\n");
    ID3D11Device* device = nullptr;
    ID3D11DeviceContext* context = nullptr;
    D3D_FEATURE_LEVEL level;
    HRESULT hr = D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0, nullptr, 0,
                                   D3D11_SDK_VERSION, &device, &level, &context);
    if (FAILED(hr)) {
        hr = D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0, nullptr, 0,
                               D3D11_SDK_VERSION, &device, &level, &context);
    }
    printf("  D3D11CreateDevice hr=0x%08lx\n", (unsigned long)hr);

    XrGraphicsBindingD3D11KHR binding{XR_TYPE_GRAPHICS_BINDING_D3D11_KHR};
    binding.device = device;
    XrSessionCreateInfo sci{XR_TYPE_SESSION_CREATE_INFO};
    sci.next = &binding;
    sci.systemId = systemId;
    XrSession session = XR_NULL_HANDLE;
    SHOW(createSession(instance, &sci, &session));

    /* 6) action set / action / 绑定 / attach / space —— 与微软样例顺序一致 */
    printf("\n[眼追动作]\n");
    XrPath gazePosePath = XR_NULL_PATH;
    XrPath profilePath = XR_NULL_PATH;
    SHOW(stringToPath(instance, "/user/eyes_ext/input/gaze_ext/pose", &gazePosePath));
    SHOW(stringToPath(instance, "/interaction_profiles/ext/eye_gaze_interaction", &profilePath));

    XrActionSetCreateInfo asci{XR_TYPE_ACTION_SET_CREATE_INFO};
    strcpy_s(asci.actionSetName, "probe_actions");
    strcpy_s(asci.localizedActionSetName, "Probe Actions");
    XrActionSet actionSet = XR_NULL_HANDLE;
    SHOW(createActionSet(instance, &asci, &actionSet));

    XrActionCreateInfo aci{XR_TYPE_ACTION_CREATE_INFO};
    strcpy_s(aci.actionName, "gaze_action");
    strcpy_s(aci.localizedActionName, "Gaze Action");
    aci.actionType = XR_ACTION_TYPE_POSE_INPUT;
    aci.countSubactionPaths = 0;
    XrAction gazeAction = XR_NULL_HANDLE;
    SHOW(createAction(actionSet, &aci, &gazeAction));

    XrActionSuggestedBinding binding2{gazeAction, gazePosePath};
    XrInteractionProfileSuggestedBinding suggested{XR_TYPE_INTERACTION_PROFILE_SUGGESTED_BINDING};
    suggested.interactionProfile = profilePath;
    suggested.countSuggestedBindings = 1;
    suggested.suggestedBindings = &binding2;
    SHOW(suggestBindings(instance, &suggested));

    XrSessionActionSetsAttachInfo attachInfo{XR_TYPE_SESSION_ACTION_SETS_ATTACH_INFO};
    attachInfo.countActionSets = 1;
    attachInfo.actionSets = &actionSet;
    if (attachSets) SHOW(attachSets(session, &attachInfo));

    XrActionSpaceCreateInfo spaceCi{XR_TYPE_ACTION_SPACE_CREATE_INFO};
    spaceCi.action = gazeAction;
    spaceCi.subactionPath = XR_NULL_PATH;
    spaceCi.poseInActionSpace.orientation.w = 1.0f;
    XrSpace gazeSpace = XR_NULL_HANDLE;
    SHOW(createActionSpace(session, &spaceCi, &gazeSpace));

    XrReferenceSpaceCreateInfo refCi{XR_TYPE_REFERENCE_SPACE_CREATE_INFO};
    refCi.referenceSpaceType = XR_REFERENCE_SPACE_TYPE_LOCAL;
    refCi.poseInReferenceSpace.orientation.w = 1.0f;
    XrSpace localSpace = XR_NULL_HANDLE;
    SHOW(createReferenceSpace(session, &refCi, &localSpace));

    if (getCurrentProfile) {
        XrInteractionProfileState profileState{XR_TYPE_INTERACTION_PROFILE_STATE};
        XrPath userEyes = XR_NULL_PATH;
        if (stringToPath) stringToPath(instance, "/user/eyes_ext", &userEyes);
        const XrResult r = getCurrentProfile(session, userEyes, &profileState);
        printf("  xrGetCurrentInteractionProfile(/user/eyes_ext) -> %d %s, profile=%llu\n",
               (int)r, ResultName(r), (unsigned long long)profileState.interactionProfile);
    }

    /* 7) 每帧：GetActionStatePose + LocateSpace */
    printf("\n[逐帧查询]\n");
    for (int frame = 0; frame < 5; ++frame) {
        XrActionStateGetInfo getInfo{XR_TYPE_ACTION_STATE_GET_INFO};
        getInfo.action = gazeAction;
        XrActionStatePose poseState{XR_TYPE_ACTION_STATE_POSE};
        const XrResult pr = getActionStatePose(session, &getInfo, &poseState);

        XrSpaceLocation location{XR_TYPE_SPACE_LOCATION};
        XrEyeGazeSampleTimeEXT sampleTime{XR_TYPE_EYE_GAZE_SAMPLE_TIME_EXT};
        location.next = &sampleTime;
        const XrResult lr = locateSpace(gazeSpace, localSpace, (XrTime)(1000000000ll * (frame + 1)),
                                        &location);
        printf("  frame %d: isActive=%d (res=%d) | flags=0x%llx (res=%d) q=(%.3f,%.3f,%.3f,%.3f) "
               "pos=(%.3f,%.3f,%.3f) sampleTime=%lld\n",
               frame, poseState.isActive, (int)pr,
               (unsigned long long)location.locationFlags, (int)lr,
               location.pose.orientation.x, location.pose.orientation.y,
               location.pose.orientation.z, location.pose.orientation.w,
               location.pose.position.x, location.pose.position.y, location.pose.position.z,
               (long long)sampleTime.time);
        Sleep(60);
    }

    printf("\n[清理]\n");
    if (gazeSpace && destroySpace) destroySpace(gazeSpace);
    if (localSpace && destroySpace) destroySpace(localSpace);
    if (session && destroySession) destroySession(session);
    if (instance && destroyInstance) destroyInstance(instance);
    if (context) context->Release();
    if (device) device->Release();
    printf("完成\n");
    return 0;
}
