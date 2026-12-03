# 开发与发布

## 开发

```shell
python -m pip install -e . pytest      # 以可编辑方式安装，同时装上 pillow、numpy
python -m pytest -q                    # 运行测试
python benchmarks/bench.py             # 渲染耗时基准
```

- 推送到 `master`、提交 PR 或推送标签时会触发 CI（`.github/workflows/ci.yml`）：三个系统 × Python 3.9~3.14
  的测试、声明的最低依赖版本测试、构建与打包检查。
- 内置字体由 `tools/build_font.py` 生成，更换或更新字体时才需要（依赖 fontTools）。

## 发布

发布由 `.github/workflows/release.yml` 自动完成，不需要 PyPI token（Trusted Publishing）。

1. 修改 `pyproject.toml` 里的 `version`。
2. 在 `README.md` 的"版本说明"里新增 `### vX.Y.Z` 段落，GitHub Release 的说明文字会从这里提取。
3. 提交并推送到 `master`。
4. 打标签并推送：

   ```shell
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```

5. 推送标签后 Actions 会依次：校验标签与版本号一致 → 构建并检查 sdist、wheel → 从 wheel 安装并运行测试
   → 发布到 PyPI → 创建 GitHub Release 并附上同样的两个文件。在仓库的 Actions 页面查看进度。

前提：PyPI 的 *Publishing* 设置里已把 GitHub 仓库 `slash-xin/tablepic` 的 `release.yml` 添加为发布者
（只需配置一次）。如果发布步骤报错提示发布者未注册，先检查该设置。

手动触发 Release 工作流（Actions 页面的 *Run workflow*）只做构建和检查，不会上传。

## 手动上传（备用）

发布工作流不可用时，可以在本地构建后用 twine 手动上传。凭据不要写进仓库里的任何文件：

- `~/.pypirc` 的 `[pypi]` 段只写 `username = __token__`。
- token 在 pypi.org 的「API tokens」里生成（建议只授权 tablepic 项目并设置有效期），存入系统钥匙串：

  ```shell
  python3.11 -m keyring set https://upload.pypi.org/legacy/ __token__
  ```

- 上传：`python -m build && twine check dist/* && twine upload dist/*`
