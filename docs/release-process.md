# 发布流程

## 测试版（Pre-release）

1. 推送代码到 `main`，等 Windows CI 通过。
2. 在 GitHub Actions 里手动运行 `Release`：
   - `tag_name` 填 `v1.2.2-pre` 这类带 `-pre` 的标签；
   - `release_name` 填可读标题；
   - `prerelease` 保持勾选。
3. 工作流会：跑测试 → `cargo build --release` → `python build.py --no-archive` →
   校验 `dist/MouseControlLayer.exe`、`native/mcl_input_backend.dll` 与版本标记 →
   打包 zip 并创建 Pre-release，同时上传 `MCL-windows-x64` 构建产物。
4. 在 Release 页面或 Actions 产物里下载 zip 测试。

也可以直接用命令行触发：

```bash
gh workflow run release.yml --ref main \
  -f tag_name=v1.2.2-pre \
  -f release_name="MCL v1.2.2 测试版" \
  -f prerelease=true
```

## 转为正式版

测试通过后，把同一个 Release 取消预发布标记即可，不需要重新构建：

```bash
gh release edit v1.2.2-pre --prerelease=false
```

正式发版建议改用不带 `-pre` 的标签（如 `v1.2.2`），在 Actions 里用该标签再跑一次，
或直接推送 `v*` 标签自动触发（标签触发的构建默认是正式版）。

## 版本号来源

- 界面版本：`ui/pages/simple_page.py` 的 `MCL_VERSION`
- 构建版本：`build.py` 读取 `README.md` 里第一条 `### v...`
- 原生后端版本：`native/mcl_input_backend.version`

发版前把这三处对齐，否则包名、界面和 DLL 版本会互相矛盾。
