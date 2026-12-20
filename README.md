# MaskAnnotator

基于 PySide6 的掩膜标注工具（X-AnyLabeling 风格），用于瓶口裂纹等缺陷的掩膜标注。

## 功能

- 图片列表浏览、进度显示、上一张/下一张
- 左键涂抹当前类别的 mask，支持橡皮擦
- **画笔大小圆圈预览**：鼠标移动时显示当前笔刷直径
- Ctrl+滚轮调笔刷宽度，滚轮缩放，空格+左键/中键平移
- 右键按住临时高对比度增强（CLAHE + gamma）
- **Ctrl+E 清空当前 mask**（可撤销）
- 撤销/重做、自动保存
- 载入已有 `masks/*.png` 或 `labels/*.json` 继续修改
- 保存单通道 mask PNG + X-AnyLabeling/LabelMe 多边形 JSON

## 运行

### 直接运行 exe

```text
dist\MaskAnnotator.exe
```

### 源码运行

```powershell
pip install -r requirements.txt
python main.py
```

## 操作

| 操作 | 功能 |
|---|---|
| 左键拖动 | 涂当前类别 mask |
| E / 工具栏“橡皮” | 切换橡皮 |
| Ctrl+滚轮 | 调笔刷宽度（1~80 px） |
| 鼠标移动 | 显示当前笔刷大小的圆圈预览 |
| 滚轮 | 缩放画布（以鼠标位置为中心） |
| 空格+左键 / 中键 | 拖动平移 |
| 右键按住 | 临时高对比度增强，松开恢复 |
| A / D | 上一张 / 下一张 |
| Ctrl+Z / Ctrl+Y | 撤销 / 重做 |
| Ctrl+S | 立即保存 |
| Ctrl+E | 清空当前图 mask（可撤销） |

## 输出

在选择的图片目录下生成：

```text
masks/<stem>.png    单通道：0=背景 1=crack 2=毛毛 3=台阶亮线 4=台阶下亮线 5=霉菌 6=水渍
labels/<stem>.json  X-AnyLabeling / LabelMe 多边形 JSON
```

载入已有标注时优先读取 `masks/<stem>.png`，否则读取 `labels/<stem>.json` 或图片同目录的 `<stem>.json`。

## 构建

```powershell
pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm MaskAnnotator.spec
```

## 目录说明

- `main.py`：程序入口与全部界面/标注逻辑
- `MaskAnnotator.spec`：PyInstaller 打包配置
- `requirements.txt`：Python 依赖
- `dist/MaskAnnotator.exe`：Windows 可执行文件
- `README.txt`：原始简短说明
