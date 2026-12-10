# 发布流程

## 版本号规则

正式版和测试版分开编号，测试版不再各占一个正式版本号：

| 类型 | 格式 | 示例 |
|------|------|------|
| 测试版 | `vX.Y.Z-pre.N` | `v1.3.0-pre.1`、`v1.3.0-pre.2` |
| 正式版 | `vX.Y.Z` | `v1.3.0` |

- 同一轮测试里 `X.Y.Z` 不变，只递增 `N`。
- 测试通过后，把预发布直接转成同名正式版，不重新构建。
- 源码版本（`ui/pages/simple_page.py` 的 `MCL_VERSION` 与 `README.md` 第一条 `### v...`）
  填正式版号 `X.Y.Z`；工作流会校验标签与源码版本一致，不一致直接失败。

## 发测试版

1. 更新 `MCL_VERSION`、`README.md` 版本历史与 `CHANGELOG.md`，推送 `main`，等 Windows CI 通过。
2. 手动运行 `Release` 工作流：

   ```bash
   gh workflow run release.yml --ref main \
     -f tag_name=v1.3.0-pre.1 \
     -f release_name="MCL v1.3.0 测试版 1" \
     -f prerelease=true
   ```

3. 工作流会依次：校验版本格式与源码版本 → 跑测试 → `cargo build --release` →
   `python build.py --no-archive` → 校验 `dist/MouseControlLayer.exe`、
   `native/mcl_input_backend.dll`、版本标记 → 打包 zip → 创建 Pre-release，
   同时上传 `MCL-windows-x64` 构建产物。
4. 从 Release 页面或 Actions 产物下载 zip 测试。

## 转正式版

测试通过后，把同一个 Release 改成正式版并改成不带后缀的标签：

```bash
gh release edit v1.3.0-pre.1 --tag v1.3.0 --prerelease=false
```

如果已经有正式版需要重新构建，也可以手动再跑一次工作流：

```bash
gh workflow run release.yml --ref main \
  -f tag_name=v1.3.0 \
  -f release_name="MCL v1.3.0" \
  -f prerelease=false
```

工作流在更新已有 Release 时会显式写入 `--prerelease=false` 或 `--prerelease`，
不会把旧状态带到新版本。

## 版本号三处来源

- 界面版本：`ui/pages/simple_page.py` 的 `MCL_VERSION`
- 构建版本：`build.py` 读取 `README.md` 中第一条 `### v...`
- 原生后端版本：`native/mcl_input_backend.version`

发版前把前两处对齐到同一个 `X.Y.Z`，否则工作流的版本校验会拒绝构建。
