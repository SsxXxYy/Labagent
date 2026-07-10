import { useEffect, useRef } from "react";

// ── 不规则气团 ──
interface Lobe {
  cx: number;
  cy: number;
  rx: number;
  ry: number;
  noise: number[];
  opacityFactor: number;
}

interface Cloud {
  x: number;
  y: number;
  lobes: Lobe[];
  speed: number;
  opacity: number;
}

const HL = { h: 38, s: 6, l: 72 };
const MID = { h: 230, s: 3, l: 56 };
const SH = { h: 235, s: 5, l: 42 };

function drawLobe(ctx: CanvasRenderingContext2D, cx: number, cy: number, lobe: Lobe, alpha: number) {
  const { rx, ry, noise } = lobe;
  const n = noise.length;
  const step = (Math.PI * 2) / n;

  ctx.beginPath();
  for (let i = 0; i <= n; i++) {
    const angle = i * step;
    const r = 0.7 + noise[i % n] * 0.5;
    const x = cx + Math.cos(angle) * rx * r;
    const y = cy + Math.sin(angle) * ry * r;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }

  const hx = cx - rx * 0.25;
  const hy = cy - ry * 0.3;
  // ponytail: 渐变半径 1.2× 覆盖噪声顶点，透明提前到 0.85 消除短轴锐边
  const gr = Math.max(rx, ry) * 1.2;
  const grad = ctx.createRadialGradient(hx, hy, gr * 0.03, cx, cy, gr);
  grad.addColorStop(0, `hsla(${HL.h}, ${HL.s}%, ${HL.l}%, ${alpha})`);
  grad.addColorStop(0.1, `hsla(${HL.h}, ${HL.s}%, ${HL.l - 5}%, ${alpha * 0.95})`);
  grad.addColorStop(0.25, `hsla(${MID.h}, ${MID.s}%, ${MID.l}%, ${alpha * 0.85})`);
  grad.addColorStop(0.5, `hsla(${SH.h}, ${SH.s}%, ${SH.l}%, ${alpha * 0.55})`);
  grad.addColorStop(0.75, `hsla(${SH.h}, ${SH.s}%, ${SH.l - 2}%, ${alpha * 0.08})`);
  grad.addColorStop(0.85, `hsla(${SH.h}, ${SH.s}%, ${SH.l - 2}%, 0)`);
  ctx.fillStyle = grad;
  ctx.fill();
}

function buildLobe(rng: () => number, cx: number, cy: number, rx: number, ry: number): Lobe {
  const n = 8 + Math.floor(rng() * 6);
  const raw: number[] = [];
  for (let i = 0; i < n; i++) raw.push(rng());
  const noise: number[] = [];
  for (let i = 0; i < n; i++) {
    const prev = raw[(i - 1 + n) % n];
    const curr = raw[i];
    const next = raw[(i + 1) % n];
    noise.push(prev * 0.25 + curr * 0.5 + next * 0.25);
  }
  return { cx, cy, rx, ry, noise, opacityFactor: 1 };
}

function buildLobes(rng: () => number, count: number, baseR: number): Lobe[] {
  const lobes: Lobe[] = [];
  const maxDist = baseR * 0.7;
  for (let i = 0; i < count; i++) {
    const angle = rng() * Math.PI * 2;
    const dist = rng() * maxDist;
    const cx = Math.cos(angle) * dist;
    const cy = Math.sin(angle) * dist * 0.5;
    const distRatio = dist / maxDist;
    const sizeBonus = 1 - distRatio * 0.5;
    const rx = baseR * (0.25 + rng() * 0.5) * sizeBonus;
    const ry = baseR * (0.18 + rng() * 0.35) * sizeBonus;
    const opacityFactor = 1 - distRatio * 0.7;
    const lobe = buildLobe(rng, cx, cy, rx, ry);
    lobe.opacityFactor = opacityFactor;
    lobes.push(lobe);
  }
  return lobes;
}

interface LayerDef {
  count: number;
  lobeCount: number;
  baseR: number;
  minSpeed: number;
  maxSpeed: number;
  opacity: number;
  yRange: number;
}

const LAYERS: LayerDef[] = [
  { count: 4, lobeCount: 20, baseR: 200, minSpeed: 0.05, maxSpeed: 0.14, opacity: 0.28, yRange: 0.4 },
  { count: 9, lobeCount: 35, baseR: 280, minSpeed: 0.1, maxSpeed: 0.3, opacity: 0.48, yRange: 0.4 },
  { count: 5, lobeCount: 45, baseR: 360, minSpeed: 0.15, maxSpeed: 0.45, opacity: 0.4, yRange: 0.4 },
];

export default function CloudyOverlay({ isScrolling = false }: { isScrolling?: boolean }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const scrollingRef = useRef(isScrolling);
  scrollingRef.current = isScrolling;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let clouds: Cloud[] = [];
    let animId: number;

    // ── 两张离屏 canvas：raw 画锐边 lobe，blurred 做一次模糊 ──
    const raw = document.createElement("canvas");
    const blurred = document.createElement("canvas");
    const rawCtx = raw.getContext("2d")!;
    const blurCtx = blurred.getContext("2d")!;

    const resize = () => {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
      raw.width = blurred.width = canvas.width;
      raw.height = blurred.height = canvas.height;
    };
    resize();
    window.addEventListener("resize", resize);

    for (const layer of LAYERS) {
      for (let i = 0; i < layer.count; i++) {
        const rng = () => Math.random();
        clouds.push({
          x: Math.random() * canvas.width * 1.4 - canvas.width * 0.2,
          y: Math.random() * canvas.height * layer.yRange - 60,
          lobes: buildLobes(rng, layer.lobeCount, layer.baseR),
          speed: layer.minSpeed + Math.random() * (layer.maxSpeed - layer.minSpeed),
          opacity: layer.opacity * (0.8 + Math.random() * 0.4),
        });
      }
    }

    const loop = () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      // 1. 所有气团锐边画到 raw
      rawCtx.clearRect(0, 0, raw.width, raw.height);
      for (const c of clouds) {
        const alpha = c.opacity;
        for (const lobe of c.lobes) {
          drawLobe(rawCtx, c.x + lobe.cx, c.y + lobe.cy, lobe, alpha * lobe.opacityFactor);
        }
      }

      // 2. raw → blurred，一次模糊消除 lobe 多边形锐边
      blurCtx.clearRect(0, 0, blurred.width, blurred.height);
      blurCtx.filter = "blur(5px)";
      blurCtx.drawImage(raw, 0, 0);
      blurCtx.filter = "none";

      // 3. 大气散射
      const haze = ctx.createRadialGradient(
        canvas.width * 0.5, 0, canvas.height * 0.06,
        canvas.width * 0.5, canvas.height * 0.32, canvas.height * 0.8,
      );
      haze.addColorStop(0, `hsla(${HL.h}, ${HL.s}%, ${HL.l}%, 0.06)`);
      haze.addColorStop(1, "hsla(0, 0%, 0%, 0)");
      ctx.fillStyle = haze;
      ctx.fillRect(0, 0, canvas.width, canvas.height);

      // 4. 软轮廓
      ctx.save();
      ctx.filter = "blur(3px)";
      ctx.globalAlpha = 0.35;
      ctx.drawImage(blurred, 0, 0);
      ctx.restore();

      // 5. 体积层
      ctx.drawImage(blurred, 0, 0);

      // 6. 移动
      for (const c of clouds) {
        c.x += c.speed * (scrollingRef.current ? 2 : 1);
        if (c.x > canvas.width + 500) {
          c.x = -500;
          c.y = Math.random() * canvas.height * 0.4 - 60;
        }
      }

      animId = requestAnimationFrame(loop);
    };

    animId = requestAnimationFrame(loop);

    return () => {
      cancelAnimationFrame(animId);
      window.removeEventListener("resize", resize);
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      className="fixed inset-0 pointer-events-none z-50"
    />
  );
}
