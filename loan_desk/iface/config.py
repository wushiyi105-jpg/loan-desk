"""产品配置：文案、字段、样例和主题只在这里改。"""

from typing import Any

PRODUCT: dict[str, Any] = {
  "name": "Loan Desk",
  "scope": "local",
  "slug": "loan-desk",
  "pkg": "loan_desk",
  "cn": "借还台",
  "kicker": "设备借出、交接与归还核对",
  "headline": "设备借给谁，配件回来没有。",
  "headline_lines": ["设备借给谁，", "配件回来没有。"],
  "deck": "把共享工具库的设备档案、预约空档、交接签收和缺件核对放在同一张台单上，最后打印成一页借还单。",
  "action": "打开今日借还台",
  "steps": [
    "选设备与时段",
    "交接签收",
    "归还核对配件"
  ],
  "fields": [
    {"name": "asset_code", "label": "设备编号", "placeholder": "例如 EQ-8841"},
    {"name": "who", "label": "借用人 / 社团", "placeholder": "例如 新媒体社"},
    {"name": "start", "label": "开始时间", "placeholder": "2026-11-30 15:00"},
    {"name": "end", "label": "结束时间", "placeholder": "2026-11-30 17:00"},
    {"name": "purpose", "label": "用途", "placeholder": "例如 招新宣讲"},
    {"name": "contact", "label": "联系方式", "placeholder": "手机或微信，可空"},
    {"name": "note", "label": "交接备注", "placeholder": "配件、现场条件或需人工确认项"}
  ],
  "sample": {
    "asset_code": "EQ-8841",
    "who": "新媒体社",
    "start": "2026-11-30 15:00",
    "end": "2026-11-30 17:00",
    "purpose": "招新宣讲",
    "contact": "13800001234",
    "note": "需要 HDMI 线和遥控器，现场有投影幕布"
  },
  "theme": {
    "bg": "#ebe9e2",
    "surface": "#fffdf6",
    "ink": "#17201f",
    "muted": "#626760",
    "line": "#c8c5b9",
    "accent": "#1d4f49",
    "accent2": "#a64a1d",
    "blue": "#365d7d",
    "radius": "6px",
    "font": "system-ui, sans-serif",
    "serif": "Georgia, 'Times New Roman', serif",
    "mono": "ui-monospace, 'Cascadia Mono', Consolas, monospace"
  },
  "layout": "board"
}
