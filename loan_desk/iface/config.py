"""产品配置：文案、字段、样例和主题只在这里改。"""

PRODUCT = {
  "name": "Loan Desk",
  "scope": "local",
  "slug": "loan-desk",
  "pkg": "loan_desk",
  "cn": "借还台",
  "kicker": "设备借用冲突与归还核对",
  "headline": "同一台设备，不能借给两个人。",
  "deck": "建物品与配件档案，查预约重叠；交接时确认配件齐套，缺件归还留待核对。",
  "action": "检查借还档期",
  "steps": [
    "登记设备与配件",
    "检查时间冲突",
    "确认借出或归还"
  ],
  "fields": [
    {
      "name": "assets",
      "label": "设备（asset,name,kit）",
      "rows": 7
    },
    {
      "name": "reservations",
      "label": "预约（asset,start,end,who）",
      "rows": 8
    },
    {
      "name": "want_start",
      "label": "查询开始",
      "rows": 1
    },
    {
      "name": "want_end",
      "label": "查询结束",
      "rows": 1
    }
  ],
  "sample": {
    "assets": "asset,name,kit\nA1,投影仪,电源;遥控器;HDMI\nA2,相机,电池;背带\nA3,三脚架,云台\nA4,录音笔,USB线\nA5,平板,充电器\nA6,灯架,灯罩",
    "reservations": "asset,start,end,who\nA1,2026-11-28 09:00,2026-11-28 12:00,社团A\nA1,2026-11-28 11:30,2026-11-28 14:00,社团B\nA2,2026-11-28 10:00,2026-11-28 16:00,社团A\nA3,2026-11-29 09:00,2026-11-29 11:00,社团C",
    "want_start": "2026-11-28 11:00",
    "want_end": "2026-11-28 13:00"
  },
  "theme": {
    "bg": "#f0f0eb",
    "surface": "#fffef9",
    "ink": "#2b2e2a",
    "muted": "#72756d",
    "line": "#d6d8cf",
    "accent": "#5b5f96",
    "accent2": "#a66b2c",
    "radius": "8px",
    "font": "system-ui, sans-serif",
    "serif": "Georgia, serif"
  },
  "layout": "split"
}
