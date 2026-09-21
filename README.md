# MouseControlLayer (MCL)

<div align="center">

[![Windows CI](https://github.com/EricDasha/MouseControlLayer/actions/workflows/windows-ci.yml/badge.svg)](https://github.com/EricDasha/MouseControlLayer/actions/workflows/windows-ci.yml)
[![Latest Release](https://img.shields.io/github/v/release/EricDasha/MouseControlLayer?color=2ea44f&label=release)](https://github.com/EricDasha/MouseControlLayer/releases/latest)
[![License](https://img.shields.io/github/license/EricDasha/MouseControlLayer)](LICENSE)
[![Windows](https://img.shields.io/badge/Windows-10%2B-0078d4?logo=windows)](#运行要求)

一个把鼠标钉在屏幕/窗口中心的小工具，顺手还带了连点、热键和简单键鼠宏。

[下载最新版](https://github.com/EricDasha/MouseControlLayer/releases/latest) · [宏配置示例](examples/mouse-macros/README.md) · [反馈问题](https://github.com/EricDasha/MouseControlLayer/issues)

<img src="docs/assets/mouse-control-layer.png" width="578" alt="MouseControlLayer 简单模式界面">

</div>

## 这工具是干嘛的

名字叫 "Mouse Control Layer"，其实就是一台**鼠标控制台**。最开始只想做一件事：把鼠标锁在屏幕正中间。用着用着发现还缺点啥——连点要自己来、侧键想绑几个动作、不同窗口要不同的规矩——索性把这些都塞了进来。

适合谁用：

- 需要把鼠标固定到一个位置的（比如 FPS 准星党）
- 想用热键开关连点的
- 想给鼠标侧键/键盘绑几个小动作的
- 想让不同窗口各用各的规则的

## 怎么下载和用

1. 打开 [Releases](https://github.com/EricDasha/MouseControlLayer/releases/latest)。
2. 下载 `MCL-*-windows-x64.zip`。
3. 解压，运行 `MouseControlLayer.exe`。
4. 热键、连点方案、目标窗口在"高级"页配；日常用"简单"页开关就行。

配置存在程序目录下的 `Mconfig.json`。要升级就留着它；想重置就退出程序把它删了再启动。

> [!TIP]
> 这程序是单实例的。双击新版没反应？多半是旧版还住在系统托盘里，先把它彻底退掉。

## 连点器怎么调

连点不是只看"多久点一下"——一个周期里还包括"鼠标按着不放多久"，有的游戏按太短会漏。

| 设置 | 意思 | 建议 |
|---|---|---|
| 点击间隔 | 这次点击开始到下次点击开始 | 100ms 约等于每秒 10 下 |
| 鼠标按住时长 | mouseDown 到 mouseUp 保持多久 | 填 0 就自动用约一半周期，限 8–50ms |
| 连点器后端 | 用什么方式发鼠标事件 | 先用 `Auto`；目标不认再换别的 |
| 触发模式 | 怎么开/停连点 | 可以切一次、按住键盘、或按住鼠标键 |
| 交换连点按钮 | 按住某个键时左/右互换 | 左右手连着点的场景比较有用 |

比如间隔 100ms、按住时长 0，生成的周期大概是这样：

```text
按下 50ms → 松开约 50ms → 下一次按下
```

分开"按下、保持、松开"比一下塞进去更容易被按帧读输入的程序识别。要"蓄力再发射"就把按住时长写长点。

## 输入后端

宏和连点可以各自选后端。一般 `Auto` 就够了，目标不响应才需要动。

| 后端 | 干嘛的 |
|---|---|
| `native-sendinput` | 默认，用打包带进来的 Rust DLL 发鼠标事件和键 |
| `python-sendinput` | 纯 Python 的 SendInput，保底用 |
| `window-message` | 给当前前台窗口发消息；普通窗口能用，游戏不一定认 |
| `virtual-hid` | 预留，目前没驱动 |
| `hardware-hid` | 预留外部硬件输入接口 |
| `serial-hid` | RP2040 真硬件 HID（要另买开发板，见下节） |

"高级"页有些名字比较绕，光标停上去 3 秒有悬停说明。

## 进阶玩法：硬件 HID（RP2040 当鼠标）

有些游戏不吃 `SendInput`——它自带"这是模拟输入"的标记，只读 Raw Input / 驱动层输入的程序会直接扔掉。`serial-hid` 后端换了一条路：一块 10 块钱的 RP2040 开发板插 USB 后**就是一个真鼠标**，MCL 从串口发指令，板子用鼠标的"身份"上报动作。目标程序眼里这就是个物理鼠标，分不出来。

想试的话，四步：

1. **买**：`RP2040-Zero` 裸板（Type-C 口，约 8–15 元）+ 一根能传数据的 Type-C→USB-A 线。别买带壳的成品（BOOTSEL 被锁，进不了烧录模式），Leonardo / ESP32 也别买。
2. **烧录**：按住板上的 `BOOTSEL` 插线 → 电脑弹出一个叫 `RPI-RP2` 的 U 盘 → 把 `rp2040/firmware/` 里的 `.uf2` 拖进去。
3. **上板**：弹出 `CIRCUITPY` U 盘后，把 `rp2040/circuitpython/` 下的 `boot.py`、`code.py`、`lib/` 文件夹拷到它根目录 → 拔了重插一次。
4. **用**：在"高级"页把连点方案后端切到 `Serial HID (RP2040 hardware)`。板子拔了再插也能用（COM 口号可能变，MCL 是按 VID/PID 自动找的，不认号）。

详细的接线、协议和验机清单在 [docs/hardware-hid-setup.md](docs/hardware-hid-setup.md)。提醒一句：点得再"真"，节奏太固定还是可能被服务器端统计，间隔里加点随机抖动更稳。

## 简单宏

宏可以直接在界面里拼，也可以读外部 JSON。下面是一段"按左键、等一下、松开"：

```json
[
  { "type": "mouseDown", "button": "left" },
  { "type": "delay", "ms": 300 },
  { "type": "mouseUp", "button": "left" }
]
```

别的语言示例和完整字段看 [examples/mouse-macros/README.md](examples/mouse-macros/README.md)。宏默认 `F12` 紧急停止，停止时会松开 MCL 还按着的键鼠。

## 兼容性说明

这工具走的是 Windows `SendInput`、窗口消息和全局 Hook，**是用户态输入工具，不是驱动**。

这几类场景它可能喂不进去：

- 比你权限更高的窗口
- 只读 Raw Input 或驱动层输入的程序
- 主动过滤模拟输入的游戏 / 反作弊
- 对前台焦点、按住时长、帧采样时机很挑的软件

排查顺序：先看权限对没对上，再看按住时长是不是太短，最后看现在选的是哪个后端。还是不行就去 [Issues](https://github.com/EricDasha/MouseControlLayer/issues) 附上目标程序、配置和日志。

## 从源码跑

### 环境

- Windows 10+
- Python 3.9+
- 依赖见 `requirements.txt`

```powershell
python -m pip install -r requirements.txt
python mouse_center_lock_gui.py
```

跑测试：

```powershell
python -m unittest discover -s tests -v
```

完整打包（语法检查 → JSON 校验 → 测试 → Rust 后端 → PyInstaller）：

```powershell
python build.py
```

产物：

```text
dist/MouseControlLayer.exe
release/MCL-<version>-windows-x64.zip
```

## 相关文档

- [更新记录](CHANGELOG.md)
- [输入后端路线图](docs/backend-roadmap.md)
- [鼠标宏配置与示例](examples/mouse-macros/README.md)
- [English](README.en.md) · [繁體中文](README.zh-Hant.md) · [日本語](README.ja.md) · [한국어](README.ko.md)

## 版本历史

### v1.2.1

- 修复关闭按钮点了没反应：不再在窗口创建后动 `WindowFlags`（那会让 Qt 重建原生窗口，按钮画得出来点不响），启动时强制激活前台，关闭按钮恢复可点
- 验证 GitHub Actions 打包流程

### v1.2.0

- 高级设置改成分类标签页：窗口、鼠标、快捷键与常规，不再挤成一列
- 连点「交换按钮」：按住绑定的快捷键或鼠标键，连点按钮在左/右键间互换（任意键都行、可单独按键）
- 修复关窗行为：第一次点关闭会问「退出 / 最小化到托盘」，可勾选记住；托盘不可用时最小化自动变退出
- 简单模式信息栏显示已配置的交换按钮来源

## License

[GPL-3.0](LICENSE)