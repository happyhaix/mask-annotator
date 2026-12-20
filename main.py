# -*- coding: utf-8 -*-
"""X-AnyLabeling 风格的掩膜标注工具（PySide6）

主要功能
  · 浏览图片列表 / 进度
  · 左键涂抹当前类别的 mask；E 或工具栏切橡皮
  · Ctrl+滚轮 调笔刷宽度；滚轮 缩放画布；空格/中键 拖动平移
  · 鼠标移动时显示当前笔刷大小的圆圈预览
  · 右键按住 → 临时高对比度增强（松开恢复）
  · Ctrl+E 清空当前 mask（可撤销）
  · 自动保存：mask PNG + X-AnyLabeling 兼容 JSON（多边形）
  · 可载入已有 mask PNG / JSON 继续修改

输出（与图片同目录下）
  masks/<stem>.png    单通道：0=背景 1=crack 2=毛毛 3=台阶亮线 4=台阶下亮线 5=霉菌 6=水渍
  labels/<stem>.json  X-AnyLabeling / LabelMe 多边形 JSON
"""
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image

from PySide6.QtCore import Qt, QPointF, QRectF, Signal
from PySide6.QtGui import QImage, QPixmap, QPainter, QColor, QPen, QKeySequence, QAction, QShortcut
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QToolBar, QListWidget,
    QListWidgetItem, QFileDialog, QLabel, QSlider, QComboBox, QPushButton, QCheckBox,
    QSplitter, QStatusBar, QMessageBox,
)

CLASSES = [
    ("crack", 1, (255, 60, 60)),
    ("毛毛", 2, (255, 165, 0)),
    ("台阶亮线", 3, (255, 230, 0)),
    ("台阶下亮线", 4, (0, 200, 120)),
    ("霉菌", 5, (60, 200, 255)),
    ("水渍", 6, (120, 120, 255)),
]
ID2LABEL = {cid: name for name, cid, _ in CLASSES}
LABEL2ID = {name: cid for name, cid, _ in CLASSES}
COLORS = {cid: np.array(rgb, np.uint8) for _, cid, rgb in CLASSES}


def np_to_qimage_rgb(arr: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    if arr.ndim == 2:
        arr = np.stack([arr] * 3, -1)
        arr = np.ascontiguousarray(arr)
    return QImage(arr.data, w, h, w * 3, QImage.Format_RGB888).copy()


def np_to_qimage_rgba(arr: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


class Canvas(QWidget):
    status_changed = Signal()
    stroke_done = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

        self.img_rgb = None
        self.pix = None
        self.pix_enh = None
        self.mask = None
        self.h = 0
        self.w = 0

        self.scale = 1.0
        self.ox = 0.0
        self.oy = 0.0

        self.brush = 5
        self.opacity = 0.5
        self.cls_id = 1
        self.erase = False
        self.enhanced = False
        self.space = False
        self._hover_pos = None

        self._stroke = False
        self._last = None
        self._pan = False
        self._pan_start = None
        self._pan_off = (0.0, 0.0)

        self.undo_stack = []
        self.redo_stack = []
        self.dirty = False

        self.overlay_pix = None

    # ---------- 载入 / 显示 ----------
    def set_image(self, rgb: np.ndarray, mask: np.ndarray):
        self.img_rgb = rgb
        self.h, self.w = rgb.shape[:2]
        if mask is None or mask.shape[:2] != (self.h, self.w):
            mask = np.zeros((self.h, self.w), np.uint8)
        self.mask = mask.astype(np.uint8)

        self.pix = QPixmap.fromImage(np_to_qimage_rgb(rgb))

        # 高对比度（仅显示）：CLAHE + gamma
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
        e = clahe.apply(gray).astype(np.float32) / 255.0
        e = np.clip(e, 0.0, 1.0) ** 0.55
        e = (e * 255).astype(np.uint8)
        enh = np.stack([e] * 3, -1)
        self.pix_enh = QPixmap.fromImage(np_to_qimage_rgb(enh))

        self.undo_stack = []
        self.redo_stack = []
        self.dirty = False
        self.enhanced = False
        self._stroke = False
        self._pan = False
        self._rebuild_overlay()
        self.fit()

    def fit(self):
        if self.w == 0 or self.h == 0:
            return
        s = min(max(1, self.width()) / self.w, max(1, self.height()) / self.h)
        self.scale = s
        self.ox = (self.width() - self.w * s) / 2.0
        self.oy = (self.height() - self.h * s) / 2.0
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.w and self.h:
            # 首次显示时适配；之后保持用户缩放
            pass

    def _rebuild_overlay(self):
        if self.mask is None:
            self.overlay_pix = None
            return
        rgba = np.zeros((self.h, self.w, 4), np.uint8)
        for _, cid, rgb in CLASSES:
            m = self.mask == cid
            if m.any():
                rgba[m] = (rgb[0], rgb[1], rgb[2], 255)
        self.overlay_pix = QPixmap.fromImage(np_to_qimage_rgba(rgba))

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(28, 28, 28))
        if self.pix is None:
            p.setPen(QColor(200, 200, 200))
            p.drawText(self.rect(), Qt.AlignCenter, "打开图片目录开始标注")
            return
        src = self.pix_enh if self.enhanced else self.pix
        tgt = QRectF(self.ox, self.oy, self.w * self.scale, self.h * self.scale)
        src_rect = QRectF(0, 0, self.w, self.h)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawPixmap(tgt, src, src_rect)
        if self.overlay_pix is not None and self.opacity > 0:
            p.setOpacity(float(self.opacity))
            p.drawPixmap(tgt, self.overlay_pix, src_rect)
            p.setOpacity(1.0)
        if self.enhanced:
            p.setPen(QColor(255, 255, 0))
            p.drawText(12, 24, "高对比度增强（松开右键恢复）")
        if self._hover_pos is not None:
            r = max(2.0, self.brush * 0.5 * self.scale)
            pos = self._hover_pos
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setBrush(Qt.NoBrush)
            # 黑边 + 亮色圈，深浅背景都可见
            p.setPen(QPen(QColor(0, 0, 0, 180), 3.0))
            rect = QRectF(pos.x() - r, pos.y() - r, 2 * r, 2 * r)
            p.drawEllipse(rect)
            p.setPen(QPen(QColor(0, 255, 255, 255) if self.erase else QColor(255, 255, 0, 255), 1.5))
            p.drawEllipse(rect)

    # ---------- 坐标 ----------
    def to_img(self, pos: QPointF):
        return ((pos.x() - self.ox) / self.scale, (pos.y() - self.oy) / self.scale)

    # ---------- 绘制 ----------
    def _value(self):
        return 0 if self.erase else self.cls_id

    def _paint_point(self, x, y):
        if self.mask is None:
            return
        r = max(1, int(round(self.brush / 2.0)))
        cv2.circle(self.mask, (int(round(x)), int(round(y))), r, self._value(), -1)
        self._rebuild_overlay()

    def _paint_line(self, p0, p1):
        if self.mask is None:
            return
        t = max(1, int(round(self.brush)))
        a = (int(round(p0[0])), int(round(p0[1])))
        b = (int(round(p1[0])), int(round(p1[1])))
        cv2.line(self.mask, a, b, self._value(), t)
        r = max(1, int(round(self.brush / 2.0)))
        cv2.circle(self.mask, b, r, self._value(), -1)
        self._rebuild_overlay()

    def clear_mask(self):
        if self.mask is None:
            return
        self.undo_stack.append(self.mask.copy())
        self.mask[:] = 0
        self._rebuild_overlay()
        self.dirty = True
        self.update()

    def undo(self):
        if not self.undo_stack:
            return
        self.redo_stack.append(self.mask.copy())
        self.mask = self.undo_stack.pop()
        self._rebuild_overlay()
        self.dirty = True
        self.update()

    def redo(self):
        if not self.redo_stack:
            return
        self.undo_stack.append(self.mask.copy())
        self.mask = self.redo_stack.pop()
        self._rebuild_overlay()
        self.dirty = True
        self.update()

    # ---------- 事件 ----------
    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            d = 1 if event.angleDelta().y() > 0 else -1
            self.brush = max(1, min(80, self.brush + d))
            self.update()
            self.status_changed.emit()
            event.accept()
            return
        f = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        mx, my = event.position().x(), event.position().y()
        ix, iy = (mx - self.ox) / self.scale, (my - self.oy) / self.scale
        self.scale = float(np.clip(self.scale * f, 0.1, 30.0))
        self.ox = mx - ix * self.scale
        self.oy = my - iy * self.scale
        self.update()
        self.status_changed.emit()

    def mousePressEvent(self, event):
        self.setFocus()
        self._hover_pos = event.position()
        if event.button() == Qt.RightButton:
            self.enhanced = True
            self.update()
            return
        if event.button() == Qt.MiddleButton or (event.button() == Qt.LeftButton and self.space):
            self._pan = True
            self._pan_start = event.position()
            self._pan_off = (self.ox, self.oy)
            self.setCursor(Qt.ClosedHandCursor)
            return
        if event.button() == Qt.LeftButton:
            if self.mask is None:
                return
            self.undo_stack.append(self.mask.copy())
            if len(self.undo_stack) > 80:
                self.undo_stack.pop(0)
            self.redo_stack.clear()
            self._stroke = True
            x, y = self.to_img(event.position())
            self._last = (x, y)
            self._paint_point(x, y)
            self.dirty = True
            self.update()

    def mouseMoveEvent(self, event):
        self._hover_pos = event.position()
        if self._pan:
            dx = event.position().x() - self._pan_start.x()
            dy = event.position().y() - self._pan_start.y()
            self.ox = self._pan_off[0] + dx
            self.oy = self._pan_off[1] + dy
            self.update()
            return
        if self._stroke:
            x, y = self.to_img(event.position())
            self._paint_line(self._last, (x, y))
            self._last = (x, y)
            self.update()
        else:
            self.update()

    def leaveEvent(self, event):
        self._hover_pos = None
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.RightButton:
            self.enhanced = False
            self.update()
            return
        if event.button() == Qt.MiddleButton or (event.button() == Qt.LeftButton and self._pan):
            self._pan = False
            self.setCursor(Qt.CrossCursor)
            return
        if event.button() == Qt.LeftButton and self._stroke:
            self._stroke = False
            self.stroke_done.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self.space = True
            self.setCursor(Qt.OpenHandCursor)
        elif event.key() == Qt.Key_Z and (event.modifiers() & Qt.ControlModifier):
            self.undo()
        elif event.key() == Qt.Key_Y and (event.modifiers() & Qt.ControlModifier):
            self.redo()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self.space = False
            if not self._pan:
                self.setCursor(Qt.CrossCursor)
        else:
            super().keyReleaseEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("掩膜标注工具 · X-AnyLabeling 风格")
        self.resize(1500, 950)

        self.img_dir = None
        self.files = []
        self.idx = -1
        self.out_masks = None
        self.out_labels = None
        self.auto_save = True

        # 左侧列表
        self.list = QListWidget()
        self.list.setFixedWidth(240)
        self.progress = QLabel("进度 0 / 0")
        self.progress.setAlignment(Qt.AlignCenter)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(4, 4, 4, 4)
        lv.addWidget(self.progress)
        lv.addWidget(self.list, 1)

        # 画布
        self.canvas = Canvas()
        self.canvas.status_changed.connect(self.refresh_status)
        self.canvas.stroke_done.connect(self.on_stroke_done)

        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(self.canvas)
        splitter.setStretchFactor(1, 1)
        self.setCentralWidget(splitter)

        self.list.currentRowChanged.connect(self.on_row_changed)

        # 工具栏
        tb = QToolBar("工具栏")
        tb.setMovable(False)
        self.addToolBar(tb)

        self.btn_open = QPushButton("打开目录")
        self.btn_open.clicked.connect(self.open_dir)
        tb.addWidget(self.btn_open)
        tb.addSeparator()

        self.btn_prev = QPushButton("◀ 上一张")
        self.btn_next = QPushButton("下一张 ▶")
        self.btn_prev.clicked.connect(lambda: self.step(-1))
        self.btn_next.clicked.connect(lambda: self.step(1))
        tb.addWidget(self.btn_prev)
        tb.addWidget(self.btn_next)
        tb.addSeparator()

        self.lbl_brush = QLabel("笔刷 5 px")
        self.slider_brush = QSlider(Qt.Horizontal)
        self.slider_brush.setRange(1, 80)
        self.slider_brush.setValue(5)
        self.slider_brush.setFixedWidth(120)
        self.slider_brush.valueChanged.connect(self.on_brush_slider)
        tb.addWidget(self.lbl_brush)
        tb.addWidget(self.slider_brush)

        tb.addWidget(QLabel("  透明度"))
        self.slider_opacity = QSlider(Qt.Horizontal)
        self.slider_opacity.setRange(0, 100)
        self.slider_opacity.setValue(50)
        self.slider_opacity.setFixedWidth(90)
        self.slider_opacity.valueChanged.connect(self.on_opacity_slider)
        tb.addWidget(self.slider_opacity)

        tb.addWidget(QLabel("  类别"))
        self.combo_cls = QComboBox()
        for name, cid, rgb in CLASSES:
            self.combo_cls.addItem(name)
        self.combo_cls.setCurrentIndex(0)
        self.combo_cls.currentIndexChanged.connect(self.on_cls_changed)
        tb.addWidget(self.combo_cls)

        self.chk_eraser = QCheckBox("橡皮(E)")
        self.chk_eraser.toggled.connect(self.on_eraser)
        tb.addWidget(self.chk_eraser)

        self.chk_auto = QCheckBox("自动保存")
        self.chk_auto.setChecked(True)
        self.chk_auto.toggled.connect(lambda v: setattr(self, "auto_save", v))
        tb.addWidget(self.chk_auto)

        tb.addSeparator()
        self.btn_undo = QPushButton("撤销")
        self.btn_redo = QPushButton("重做")
        self.btn_clear = QPushButton("清空(Ctrl+E)")
        self.btn_fit = QPushButton("适应窗口")
        self.btn_save = QPushButton("保存")
        self.btn_undo.clicked.connect(self.canvas.undo)
        self.btn_redo.clicked.connect(self.canvas.redo)
        self.btn_clear.clicked.connect(self.canvas.clear_mask)
        self.btn_fit.clicked.connect(self.canvas.fit)
        self.btn_save.clicked.connect(lambda: self.save_current(force=True))
        tb.addWidget(self.btn_undo)
        tb.addWidget(self.btn_redo)
        tb.addWidget(self.btn_clear)
        tb.addWidget(self.btn_fit)
        tb.addWidget(self.btn_save)

        self.setStatusBar(QStatusBar())

        # 快捷键 A / D / E
        QShortcut(QKeySequence("A"), self, activated=lambda: self.step(-1))
        QShortcut(QKeySequence("D"), self, activated=lambda: self.step(1))
        QShortcut(QKeySequence("E"), self, activated=self.toggle_eraser)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=lambda: self.save_current(force=True))
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self.canvas.clear_mask)

    # ---------- 工具 ----------
    def on_brush_slider(self, v):
        self.canvas.brush = v
        self.canvas.update()
        self.refresh_status()

    def on_opacity_slider(self, v):
        self.canvas.opacity = v / 100.0
        self.canvas.update()

    def on_cls_changed(self, i):
        if i < 0:
            return
        self.canvas.cls_id = CLASSES[i][1]
        self.refresh_status()

    def on_eraser(self, v):
        self.canvas.erase = bool(v)
        self.canvas.update()
        self.refresh_status()

    def toggle_eraser(self):
        self.chk_eraser.setChecked(not self.chk_eraser.isChecked())

    # ---------- 目录 / 文件 ----------
    def open_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择图片目录")
        if not d:
            return
        self.load_dir(d)

    def load_dir(self, d):
        self.img_dir = d
        self.out_masks = os.path.join(d, "masks")
        self.out_labels = os.path.join(d, "labels")
        exts = (".jpg", ".jpeg", ".png", ".bmp")
        self.files = sorted(f for f in os.listdir(d)
                            if f.lower().endswith(exts) and os.path.isfile(os.path.join(d, f)))
        self.list.blockSignals(True)
        self.list.clear()
        self.list.blockSignals(False)
        if not self.files:
            QMessageBox.information(self, "提示", "该目录下没有找到图片")
            return
        for f in self.files:
            item = QListWidgetItem(self._item_text(f))
            self.list.addItem(item)
        self.idx = -1
        self.load_index(0)

    def _item_text(self, f):
        stem = os.path.splitext(f)[0]
        done = (os.path.isfile(os.path.join(self.out_masks, stem + ".png")) or
                os.path.isfile(os.path.join(self.out_labels, stem + ".json")) or
                os.path.isfile(os.path.join(self.img_dir, stem + ".json")))
        return ("✓ " if done else "○ ") + f

    def _refresh_item(self, i):
        if 0 <= i < self.list.count():
            self.list.item(i).setText(self._item_text(self.files[i]))

    def _update_progress(self):
        n = len(self.files)
        done = 0
        for f in self.files:
            stem = os.path.splitext(f)[0]
            if (os.path.isfile(os.path.join(self.out_masks, stem + ".png")) or
                    os.path.isfile(os.path.join(self.out_labels, stem + ".json")) or
                    os.path.isfile(os.path.join(self.img_dir, stem + ".json"))):
                done += 1
        self.progress.setText("进度 %d / %d" % (done, n))

    def load_index(self, i):
        if not self.files or i < 0 or i >= len(self.files):
            return
        self.idx = i
        f = self.files[i]
        stem = os.path.splitext(f)[0]
        p = os.path.join(self.img_dir, f)
        try:
            rgb = np.array(Image.open(p).convert("RGB"))
        except Exception as e:
            QMessageBox.warning(self, "读图失败", "%s\n%s" % (f, e))
            return
        h, w = rgb.shape[:2]
        mask = np.zeros((h, w), np.uint8)

        # 优先载入已有 mask PNG；否则 JSON（labels 目录或同目录）
        mp = os.path.join(self.out_masks, stem + ".png") if self.out_masks else ""
        jp = os.path.join(self.out_labels, stem + ".json") if self.out_labels else ""
        if mp and os.path.isfile(mp):
            try:
                m = np.array(Image.open(mp))
                if m.ndim == 3:
                    m = m[:, :, 0]
                if m.shape != (h, w):
                    m = np.array(Image.fromarray(m).resize((w, h), Image.NEAREST))
                mask = m.astype(np.uint8)
            except Exception:
                pass
        else:
            jpath = None
            for cand in (jp, os.path.join(self.img_dir, stem + ".json")):
                if cand and os.path.isfile(cand):
                    jpath = cand
                    break
            if jpath:
                mask = self._json_to_mask(jpath, h, w, mask)

        self.canvas.set_image(rgb, mask)
        self.slider_brush.setValue(self.canvas.brush)
        self.slider_opacity.setValue(int(round(self.canvas.opacity * 100)))
        self.list.blockSignals(True)
        self.list.setCurrentRow(i)
        self.list.blockSignals(False)
        self._update_progress()
        self.refresh_status()

    def _json_to_mask(self, path, h, w, mask):
        try:
            obj = json.load(open(path, encoding="utf-8"))
        except Exception:
            return mask
        for sh in obj.get("shapes", []):
            lab = sh.get("label")
            cid = LABEL2ID.get(lab, 0)
            if cid == 0:
                continue
            st = sh.get("shape_type", "polygon")
            pts = sh.get("points", [])
            if not pts:
                continue
            if st == "rectangle" and len(pts) == 2:
                (x1, y1), (x2, y2) = pts
                cv2.rectangle(mask, (int(x1), int(y1)), (int(x2), int(y2)), cid, -1)
            elif st == "polygon" or len(pts) >= 3:
                cv2.fillPoly(mask, [np.array(pts, np.int32)], cid)
        return mask

    def step(self, delta):
        if not self.files:
            return
        ni = self.idx + delta
        if ni < 0 or ni >= len(self.files):
            return
        self.save_current(force=False)
        self.load_index(ni)

    def on_row_changed(self, row):
        if row < 0 or row == self.idx:
            return
        self.save_current(force=False)
        self.load_index(row)

    # ---------- 保存 ----------
    def mask_to_shapes(self, mask):
        shapes = []
        for name, cid, rgb in CLASSES:
            m = (mask == cid).astype(np.uint8)
            if not m.any():
                continue
            cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in cs:
                if len(c) < 3 or cv2.contourArea(c) < 1.5:
                    continue
                ap = cv2.approxPolyDP(c, 0.8, True)
                if len(ap) >= 3:
                    shapes.append({
                        "label": name, "text": "",
                        "points": ap.reshape(-1, 2).tolist(),
                        "group_id": None, "shape_type": "polygon", "flags": {},
                    })
        return shapes

    def save_current(self, force=False):
        if self.idx < 0 or not self.files:
            return
        if not force and not self.canvas.dirty:
            return
        if not self.auto_save and not force:
            return
        os.makedirs(self.out_masks, exist_ok=True)
        os.makedirs(self.out_labels, exist_ok=True)
        f = self.files[self.idx]
        stem = os.path.splitext(f)[0]
        mask = self.canvas.mask
        if mask is None:
            return
        Image.fromarray(mask.astype(np.uint8), mode="L").save(
            os.path.join(self.out_masks, stem + ".png"))
        obj = {
            "version": "5.0.1", "flags": {},
            "shapes": self.mask_to_shapes(mask),
            "imagePath": f, "imageData": None,
            "imageHeight": int(mask.shape[0]), "imageWidth": int(mask.shape[1]),
        }
        with open(os.path.join(self.out_labels, stem + ".json"), "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)
        self.canvas.dirty = False
        self._refresh_item(self.idx)
        self._update_progress()
        self.refresh_status()

    def on_stroke_done(self):
        if self.auto_save:
            self.save_current(force=False)

    def refresh_status(self):
        if self.idx < 0:
            self.statusBar().showMessage("就绪")
            return
        f = self.files[self.idx]
        self.lbl_brush.setText("笔刷 %d px" % self.canvas.brush)
        if self.slider_brush.value() != self.canvas.brush:
            self.slider_brush.blockSignals(True)
            self.slider_brush.setValue(self.canvas.brush)
            self.slider_brush.blockSignals(False)
        txt = "%s | 类别 %s | 笔刷 %d px | 缩放 %d%%" % (
            f, ID2LABEL.get(self.canvas.cls_id, "?"), self.canvas.brush,
            int(round(self.canvas.scale * 100)))
        if self.canvas.erase:
            txt += " | 橡皮"
        self.statusBar().showMessage(txt)

    def closeEvent(self, event):
        self.save_current(force=False)
        event.accept()


def main():
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
