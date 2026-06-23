# DNF IMG 坐标编辑器

用于可视化调整 DNF IMG 帧的 `x/y` 绘制偏移。

## 当前版本

- 单帧拖动修改坐标
- 原始位置半透明对比
- 数字输入修改 `x/y`
- 选中帧批量位移
- 全部帧整体位移
- 边缘锁定：开启后，拖动或输入坐标不会移动到负坐标
- 移动或应用坐标后自动保存到同目录 `%原文件名.npk`
- 原始坐标和当前坐标自动备份到同目录 `%原文件名.origin_coords.json`
- 手动保存副本时默认文件名也是 `%原文件名.npk`
- 已修改的 IMG 会在左侧 IMG 列表中变色
- 保存为新 NPK，并校验写入坐标
- 保存时会刷新标准 NPK header checksum

保存逻辑只 patch IMG 帧头中的 `x/y` int32 字段，不重编码像素，不改变 IMG/NPK 文件长度。

## 本地运行

```powershell
E:\DNFAutoPlay\DNFtoolall\.build-venvs\dnf_img_coord_editor\Scripts\python.exe main.py
```

## 测试

```powershell
E:\DNFAutoPlay\DNFtoolall\.build-venvs\dnf_img_coord_editor\Scripts\python.exe -m pytest tests
```
