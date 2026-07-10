# WebUI/CLAUDE.md

TypeScript + React + Tailwind 前端（Vite 开发服务器）。

## 架构

```
App.tsx (weather + instrument state) → ChatPanel → MessageBubble (ReactMarkdown)
                                    │
                                    ├── Overlay 组件 (Canvas 2D)
                                    └── InstrumentPanel (可拖动设备卡片)
```

## 文件

- **`App.tsx`**: 天气状态 + 仪器设备状态 + `overlayMap` 渲染叠加层。传递 `instrumentDevices` 到 ChatPanel
- **`ChatPanel.tsx`**: 聊天界面（40% 左）+ 设备面板（60% 右，`lg` 以上显示）。渐变背景交叉淡入淡出。滚动时 `onScrolling(true)` → 300ms debounce → `onScrolling(false)`。rAF 节流 `computeBlurs`。状态栏显示**累计 token**（`cumulativeUsage`，多条消息累加，不清零）。`/` 命令支持 `clear` / `清空` / `清屏` / `新对话` / `new`，触发 clearing 动画后重连新 session。每条消息左侧固定 `w-[72px]` token 列，无数据时占位空白，避免突然出现挤压布局
- **`InstrumentPanel.tsx`**: 可拖动设备卡片（`w-80` 固定宽度 320px）。标题栏拖拽，边界限制在右面板内。`grid-cols-5 text-center` 五列等宽居中显示 CH1/CH2 通道数据。频率自动换算 kHz/MHz，通道开启整行变绿。波形为 USER/ARB 时直接显示內建名称（`arbName` 字段）。仅显示波形发生器（`isWaveformGen` 通过 idn+address 关键词匹配）。header 显示名：`displayName || model || idn`，可点击 inline 重命名（型号不可作为重命名，与 model 相同视为取消命名），发送 `instrument_rename` 到后端。`localName` 本地缓存改名立即生效
- **`MessageBubble.tsx`**: `React.memo` 包裹，`ReactMarkdown` 渲染（GFM + KaTeX 公式）。`clearing` prop 触发动画（模糊→淡出 0.8s）
- **`useWebSocket.ts`**: WebSocket hook，分发 `chat_token` / `background` / `cleared` / `usage` / `instrument_state`。`InstrumentDevice` 类型包含 address/idn/serial/displayName/**model**/channels。`ChannelData` 含可选的 `arbName?: string` 字段
- **`weatherTheme.ts`**: 单一数据源 — `WeatherType`（7 种）、`bgGradient` 映射、`defaultWeather`
- **Overlay 组件**: 均接受 `isScrolling?: boolean` prop
  - `RainOverlay.tsx`: Canvas 2D 雨滴线条（发光+渐变核心+溅射环）。滚动时速度降至 20%
  - `SunnyOverlay.tsx`: 金色浮动粒子（朝霞/晚霞共用）
  - `NightOverlay.tsx`: Canvas 2D 银河 + 星星闪烁。每颗星随机频率 1.0~4.5，时间步长 0.014/0.06（静止/滚动）
  - `SunRayOverlay.tsx`: Canvas 2D 丁达尔光柱（24 条射线）
  - `CloudyOverlay.tsx`: 体积云。云朵屏幕上方 40% 区域（yRange 0.4，-60px 溢出），滚动时 2x 加速
- **`main.tsx`**: 入口，引入 KaTeX CSS
- **`index.css`**: Tailwind + 自定义滚动条（4px, 白色 8%）+ `@keyframes clearBubble`

## 天气 → 背景渐变

七种天气类型，`weatherTheme.ts` 中定义 CSS 渐变字符串：

| 天气 | 渐变 | 叠加层 |
|---------|----------|---------|
| sunrise 朝霞 | radial (10% 92%) 金→暖粉→蓝靛 | SunnyOverlay |
| clear 白天/晴 | radial (60% -12%) 淡蓝→亮蓝→深蓝 | SunRayOverlay |
| sunset 晚霞 | radial (105% 108%) 深橙→赤霞→深藏蓝 | SunnyOverlay |
| night 夜晚 | radial (70% 20%) 墨蓝→深蓝→暗紫 | NightOverlay |
| cloudy 阴 | linear 深灰→暖紫灰→浅暖灰 | CloudyOverlay |
| rain 雨 | linear 深灰→暖紫灰→浅暖灰（同阴天） | RainOverlay |
| snow 雪 | radial (50% 8%) 岩蓝灰→银蓝灰→珍珠白 | 无 |

交叉淡入淡出：底层显示目标渐变，顶层旧渐变 CSS `transition-opacity duration-1000` 淡出，1.2s 后清理。

## Markdown + 公式

`MessageBubble` 使用 `react-markdown` + `remark-gfm` + `remark-math` + `rehype-katex`。支持 GFM 表格/代码块、`$...$` 行内公式、`$$...$$` 块级公式。

## /clear 动画

`clearing` state → `animate-[clearBubble_0.8s_ease-in_forwards]`：30% 处模糊至 12px，100% 处 opacity=0 + blur=16px。800ms 后 `setMessages([])`。

## 滚动雨滴减速

`ChatPanel` 滚动 → `onScrolling(true)` → 300ms 无滚动 → `onScrolling(false)` → `App` → `RainOverlay` 的 `scrollingRef`。滚动时雨速 `* 0.2`。

## 动态模糊

`ChatPanel.computeBlurs()` — 消息距视口中心越远越模糊（max 8px, 50px 距离饱和）。rAF 节流，`React.memo` 跳过未变化消息的 `ReactMarkdown` 重渲染。

## 体积云（CloudyOverlay）

`CloudyOverlay.tsx` — 不规则气团叠加的体积云效果。

**结构**：三层视差（远景 2 朵 / 中景 4 朵 / 近景 2 朵），每朵云由 20-45 个不规则气团（lobe）叠加而成。

**气团生成**：
- 椭圆基础 + 8-14 个方向角的平滑噪声 → 不规则轮廓
- 距云中心越近 → 气团越大、越浓（`opacityFactor`: 中心 1.0 → 边缘 0.3）
- 每个气团用 `createRadialGradient` 填充，高光偏左上（模拟漫射顶光），5 色阶：暖白 → 中性灰 → 冷深灰 → 边缘全透明

**融合**：
- 所有云的所有气团画到一张**屏幕尺寸离屏 canvas**，渐变边缘自然渗透融合
- 再分两层输出到主 canvas：`blur(3px)` 软轮廓 + 无模糊清晰层

**色板**：暖灰调 — 高光 `hsl(38,6%,82%)` / 中调 `hsl(230,3%,56%)` / 阴影 `hsl(235,5%,32%)`

**性能**：~400 个不规则多边形 + 径向渐变 + 全屏离屏融合 / 帧。滚屏时云速降至 12%。

## 添加叠加层

1. 创建 `XxxOverlay.tsx`:
   - `useRef<HTMLCanvasElement>(null)` + `useEffect` + `requestAnimationFrame`
   - `fixed inset-0 pointer-events-none z-50`
   - 接受 `{ isScrolling?: boolean }` props
   - resize 监听同步 canvas 尺寸
2. 在 `App.tsx` 的 `overlayMap` 中注册
3. 在 `weatherTheme.ts` 中添加渐变
4. 在 `agent.py` 的 `set_theme` 和 `server.py` 的 `_parse_weather` 中添加关键词

## 命令

```bash
cd WebUI && npm run dev    # :5173
cd WebUI && npm run build  # 生产构建
```

## 依赖

**实际安装版本**（package.json）: `react@^18.3`、`react-dom@^18.3`、`katex@^0.17`、`react-markdown@^10`、`remark-gfm@^4`、`remark-math@^6`、`rehype-katex@^7`、`vite@^8`、`tailwindcss@^3.4`、`typescript@^6`、`postcss`、`autoprefixer`。

*未使用的残留依赖*（可删）: `html2canvas`、`zogra-renderer`、`@types/katex`。
