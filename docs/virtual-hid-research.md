# 软件虚拟 HID 鼠标方案调研（NIKKEAutoScript）

调研对象：<https://github.com/megumiss/NIKKEAutoScript>，重点看它的 PC 客户端点击链路。
结论：它的“驱动级”方案依赖罗技 G HUB 的虚拟鼠标内核驱动，不适合直接并入本项目；
可借鉴的是检测思路和点击节拍，不是驱动本体。

## NKAS 的方案

- 入口：`module/device/win/virtual_mouse/input.py`（`VirtualMouseInput` 只替换 8 个鼠标原语）。
- 发送：`module/device/win/virtual_mouse/driver_mouse.py`
  - 用 SetupAPI 按接口类 GUID `{1abc05c0-c378-41b9-9cef-df1aba82b015}` 枚举设备接口；
  - `CreateFileW` 打开接口，`NtDeviceIoControlFile` 发 IOCTL `0x2A2010`；
  - 每次提交 7 字节 HID 报告：`struct '<BBhhB'` = buttons, 0, dx, dy, wheel；
  - 按键与滚轮全部走这条通道，移动可选“相对报告闭环”或 `SetCursorPos` 直定位。
- 驱动来源：罗技 G HUB 的 `logi_joy_bus_enum` / `logi_joy_xlcore` / `logi_joy_vir_hid`
  三个内核组件，由 `module/tools/virtual_mouse_driver.py` 和随包 PowerShell 脚本安装。
  报告经真实 HID 协议栈进入系统，因此低层钩子看到的 `MSLLHOOKSTRUCT.flags == 0`，
  没有 `LLMHF_INJECTED` 标记。
- 可靠性：接口存在不代表通道可用。子设备变成幽灵设备（设备管理器代码 45）时接口照旧
  存在、IOCTL 照旧成功，报告被静默丢弃；所以它同时检查 `sub_device_present()`。
- 节拍经验：单击按住 0.09 s；相对移动 4 ms 一份报告、分步逼近并在线估计增益；
  用 `NtSetTimerResolution` 把 sleep 精度提到 0.5 ms。

## 为什么本项目不直接并入

1. **授权风险**：驱动包是罗技的二进制，NKAS 随包分发不等于我们也有再分发权。
   本仓库是 GPL-3.0，混入来源不明的闭源内核驱动不合适。
2. **安装成本**：需要管理员权限装内核驱动，杀软会拦，卸载/升级归 G HUB 管；
   驱动更新后 IOCTL 或设备 GUID 可能变化。
3. **我们的替代品更干净**：RP2040 已经是真实 USB HID，物理层就绕过了注入标记，
   没有驱动授权和安装问题；软件虚拟 HID 只是给“没有小板”的用户多一条路。
4. **可检测性并没有质变**：虚拟鼠标仍是可枚举的 HID 设备，游戏可以查设备名/供应商 ID，
   只是绕过了 `LLMHF_INJECTED` 这一类检查，不是隐身。

## 如果要并入，建议的形态

- 在 `services/input_backends.py` 的 `virtual-hid` 占位后端上做**检测 + 可选适配**：
  - 只检测接口 GUID 与 `PID_C231` 子设备是否存在，状态栏显示“驱动已安装/未安装”；
  - 驱动存在时才允许选择该后端，未安装时明确提示“需自行安装 G HUB 虚拟鼠标驱动”，
    仓库不附带任何罗技二进制；
  - 发送侧复用 7 字节报告与 IOCTL 0x2A2010，失败即回退现有后端。
- 工作量估计：检测 0.5 天，发送与回退 1 天，UI/文档/测试 1 天。
- 更稳妥的长期方案是找**开源且可签名**的虚拟 HID 驱动（如 Interception）做可选依赖，
  但同样需要管理员安装，且要自行处理签名与杀软误报。

## 对本项目立即可用的两点

1. **点击按住时长**：NKAS 实测 0.06–0.09 s 才被游戏接受，我们默认的 20 ms 可能偏短。
   建议在预设里加一档“兼容（90 ms）”，或在检测到目标窗口时提示调大 `clickHoldMs`。
2. **相对移动分片**：RP2040 固件单条命令只接受 ±127，已在 `serial_hid_backend.py`
   按 127 分片；如果以后做软件虚拟 HID，也应保持“小步多报”的节奏，而不是一次大位移。
