# MouseControlLayer

<div align="center">

[![Windows CI](https://github.com/EricDasha/MouseControlLayer/actions/workflows/windows-ci.yml/badge.svg)](https://github.com/EricDasha/MouseControlLayer/actions/workflows/windows-ci.yml)
[![Latest Release](https://img.shields.io/github/v/release/EricDasha/MouseControlLayer?color=2ea44f&label=release)](https://github.com/EricDasha/MouseControlLayer/releases/latest)
[![License](https://img.shields.io/github/license/EricDasha/MouseControlLayer)](LICENSE)
[![Windows](https://img.shields.io/badge/Windows-10%2B-0078d4?logo=windows)]

</div>

<p align="center" style="margin-bottom: 0px !important;">
<img width="600" src="./docs/assets/mouse-control-layer.png"><br/>
</p>

Windows 鼠标控制层工具，支持鼠标锁定、自动连点、热键与简单宏，并提供可选的 RP2040 硬件 HID 输入后端，用于绕过部分游戏对模拟输入的直接过滤。

- [最新 Release<img src="https://img.shields.io/github/v/release/EricDasha/MouseControlLayer?color=green" />](https://github.com/EricDasha/MouseControlLayer/releases/latest)
- [宏配置示例](examples/mouse-macros/README.md)
- [反馈问题](https://github.com/EricDasha/MouseControlLayer/issues)

## Release 自动构建

推送 `v*` SemVer tag 后，GitHub Actions 会自动构建并发布 Release：

```bash
git tag v1.2.1
git push origin v1.2.1
```

每个 Release 包含：

- `MCL-<version>-windows-x64.zip`：PyInstaller 打包的 Windows x64 可执行文件。
- `MCL-<version>-windows-x64.zip.sha256`：Release 产物的 SHA-256 校验值。

也可在 GitHub Actions 的 `Release` workflow 中手动输入一个已存在的 tag 重新构建。

## 🚀 功能

- **鼠标锁定**：虚拟屏幕中心、主显示器中心、当前窗口中心或自定义坐标
- **自动连点**：切换启动、按住键盘启动、按住鼠标键启动；按住交换键可左右互换连点按钮；多方案独立保存
- **简单宏**：鼠标点击/按下/松开、键盘按键、延迟、循环、移动和滚轮，可界面拼装或加载外部 JSON
- **窗口规则**：按进程或窗口生效，支持前台切换时自动锁定/解锁
- **输入后端**：`SendInput` 系（原生/Python）、`window-message`、以及 RP2040 硬件 HID（见下）
- **日常使用**：系统托盘、全局热键、开机启动、深浅主题、多语言

## How to Dev

### env

- Windows 10+
- Python 3.9+

### dev

```bash
python -m pip install -r requirements.txt
python mouse_center_lock_gui.py
```

### test

```bash
python -m unittest discover -s tests -v
```

### build

完整打包（语法检查 → JSON 校验 → 测试 → Rust 后端 → PyInstaller）：

```bash
python build.py
```

产物：

```text
dist/MouseControlLayer.exe
release/MCL-<version>-windows-x64.zip
```

可选参数：`--skip-test` 跳过单元测试，`--dev` 开发构建（含调试信息），`--clean-only` 仅清理构建产物。

## 📚 主要实现方法

### 输入后端

全部输入通过统一的「按下 → 保持 → 松开」链路分开发送，避免 down/up 落在同一个 `SendInput` 批次而被按帧读取输入的程序漏掉。`Mouse down hold (ms)` 设为 `0` 时使用自动 50% 占空比并限制在 8–50ms。

| 后端 | 说明 |
|---|---|
| `native-sendinput` | 默认，使用打包的 Rust DLL 发送事件（scan-code / Unicode） |
| `python-sendinput` | Python/ctypes SendInput 保底路径 |
| `window-message` | 向当前前台窗口消息链发送输入 |
| `virtual-hid` / `hardware-hid` | 预留接口，尚无可用驱动 |
| `serial-hid` | RP2040 硬件 HID，经 USB CDC 串口通信（需另购开发板） |

### 硬件 HID（RP2040 真鼠标）

`SendInput` 事件自带系统注入标记，只读 Raw Input / 驱动层输入的程序会直接丢弃。`serial-hid` 后端绕过这一点：RP2040 开发板经 USB 枚举成 **HID 鼠标**，MCL 串口发命令，板子上报 HID 事件，目标程序视为物理鼠标。

准备与烧录：

1. 购买 `RP2040-Zero` 裸板（Type-C，约 8–15 元）与一根可传数据的 Type-C→USB-A 线。
2. 按住 `BOOTSEL` 插线 → 弹出 `RPI-RP2` U 盘 → 将 `rp2040/firmware/` 的 `.uf2` 拖入。
3. `CIRCUITPY` 出现后，将 `rp2040/circuitpython/` 的 `boot.py`、`code.py`、`lib/` 拷入根目录，拔插一次。
4. 在「高级」页将连点方案后端切至 `Serial HID (RP2040 hardware)`。

板子拔插 COM 口号可能变化，MCL 按 VID/PID 自动识别，不依赖固定端口。完整接线、协议与验机清单见 [docs/hardware-hid-setup.md](docs/hardware-hid-setup.md)。C 固件（TinyUSB）源码在 `rp2040/src/`，需 Pico SDK 编译。

## 兼容性

MCL 是用户态输入工具（`SendInput`、窗口消息、全局 Hook），不是驱动。以下场景可能无法接收模拟输入：

- 以更高管理员权限运行的窗口
- 只读 Raw Input 或驱动层输入的程序
- 主动过滤 injected input 的游戏或反作弊环境
- 对前台焦点、按下时长或帧采样时机要求严格的程序

排查顺序：目标程序与 MCL 权限是否一致 → 连点按住时长是否过短 → 当前方案选择的后端。仍无法工作时，到 [Issues](https://github.com/EricDasha/MouseControlLayer/issues) 附上目标程序、配置和日志。

## 相关文档

- [更新记录](CHANGELOG.md)
- [输入后端路线图](docs/backend-roadmap.md)
- [硬件 HID 接线/协议/验机](docs/hardware-hid-setup.md)
- [软件虚拟 HID 方案调研](docs/virtual-hid-research.md)
- [发布流程（预发布 → 正式版）](docs/release-process.md)
- [鼠标宏配置与示例](examples/mouse-macros/README.md)

## 版本历史

### v1.3.0

- 修复部分游戏（如《猎人：荒野的召唤》）吞掉全局热键消息导致 F1 切换锁定无反应：新增低级键盘钩子兜底，双路去重
- 快捷键设置只保留「切换」：锁定与解锁不再单独占用全局热键，减少重复与误触
- 简单页的配置摘要与锁定按钮只显示切换热键
- 简单页与高级页显示 RP2040 小板连接状态（已连接 COMx / 未检测到），每 3 秒刷新
- 测试版与正式版分开编号：测试版使用 `vX.Y.Z-pre.N`，验收后转为同名 `vX.Y.Z` 正式版
- 修复开启连点器时鼠标卡顿、无法移动：输入钩子回调不再同步启动连点，改为排队交给主事件循环处理

### v1.2.2

- 修复切换连点方案时宏配置被旧界面值覆盖、重复热键导致全部热键失效、配置写入中断损坏等问题
- 设置保存改为原子写入；异常配置值不再导致启动失败
- 串口小板后端不再把侧键错误当左键，移动超过 127 像素自动分片
- 简单页与高级页显示小板连接状态（未连接 / 已连接 COMx），每 3 秒刷新
- Rust 原生后端修正扩展键（方向键等）扫描码标志

### v1.2.1

- 修复窗口关闭按钮点了没反应：启动后不再篡改 `WindowFlags`，并强制前台激活
- 新增 RP2040 `serial-hid` 硬件 HID 输入后端
- 界面显示版本号；README 重写

### v1.2.0

- 高级设置改为引擎、窗口、鼠标、快捷键与常规分类标签页
- 连点「交换按钮」：按住绑定键时连点按钮在左/右键互换
- 修复关窗行为：首次点击关闭询问「退出 / 最小化到托盘」，可记忆选择

## 📜 License

[GPL-3.0](LICENSE)