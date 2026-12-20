掩膜标注工具（PySide6，X-AnyLabeling 风格）
============================================

运行
----
  pip install -r requirements.txt
  python main.py

操作
----
  左键拖动          涂当前类别 mask
  E / 工具栏"橡皮"   切橡皮
  Ctrl+滚轮          调笔刷宽度（1~80 px）
  鼠标移动           显示当前笔刷大小的圆圈预览
  滚轮               缩放画布（以鼠标位置为中心）
  空格+左键 / 中键    拖动平移
  右键按住           临时高对比度增强（CLAHE+gamma），松开恢复
  A / D              上一张 / 下一张
  Ctrl+Z / Ctrl+Y    撤销 / 重做
  Ctrl+S             立即保存
  Ctrl+E             清空当前图 mask（可撤销）
  工具栏"清空"       清空当前图 mask（可撤销）

输出（图片目录下）
------------------
  masks/<stem>.png   单通道：0 背景 1 crack 2 毛毛 3 台阶亮线 4 台阶下亮线 5 霉菌 6 水渍
  labels/<stem>.json X-AnyLabeling/LabelMe 多边形 JSON

载入已有标注
------------
  优先读 masks/<stem>.png；
  否则读 labels/<stem>.json 或图片同目录的 <stem>.json（X-AnyLabeling JSON，多边形）。
  左侧列表 ✓ 表示已有标注（三类来源任一）。

备注
----
  自动保存默认开：每一笔结束、切图、关窗口时保存。
  高对比度只影响显示，不改动原图与保存的 mask。
  jpg/png 读取用 Pillow（避免 cv2 中文路径问题），mask 用 numpy/cv2 处理。
