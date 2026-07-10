import { useEffect, useRef } from "react";

interface Ray {
  angle: number;
  baseAngle: number;
  width: number;
  life: number;
  lifeSpeed: number;
  phase: number;
  warmth: number;
}

const MAX_RAYS = 24;

export default function SunRayOverlay({ isScrolling: _ }: { isScrolling?: boolean }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let rays: Ray[] = [];
    let animId: number;
    let t = 0;
    let spawnTimer = 0;
    let offscreen: HTMLCanvasElement;
    let offCtx: CanvasRenderingContext2D;

    const resize = () => {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
      offscreen = document.createElement("canvas");
      offscreen.width = canvas.width;
      offscreen.height = canvas.height;
      offCtx = offscreen.getContext("2d")!;
    };
    resize();
    window.addEventListener("resize", resize);

    const W = canvas.width;
    const H = canvas.height;
    const sunX = W * 0.6;
    const sunY = H * -0.12;

    const spawnRay = () => {
      const baseAngle = (Math.random() - 0.55) * 1.8;
      rays.push({
        angle: baseAngle,
        baseAngle,
        width: 0.03 + Math.random() * 0.09,
        life: 0,
        lifeSpeed: 0.00085 + Math.random() * 0.00055,
        phase: Math.random() * Math.PI * 2,
        warmth: Math.random() ** 1.5,
      });
    };

    const loop = () => {
      ctx.clearRect(0, 0, W, H);
      offCtx.clearRect(0, 0, W, H);
      t += 0.002;

      spawnTimer--;
      if (spawnTimer <= 0 && rays.length < MAX_RAYS) {
        spawnRay();
        spawnTimer = 2 + Math.floor(Math.random() * 12);
      }

      for (const r of rays) r.life += r.lifeSpeed;
      rays = rays.filter((r) => r.life < 1.0);

      // Draw sun glow + rays to offscreen canvas
      const glowAlpha = 0.05;
      const sunGlow = offCtx.createRadialGradient(sunX, sunY, 0, sunX, sunY, W * 0.5);
      sunGlow.addColorStop(0, `rgba(255,248,225,${glowAlpha})`);
      sunGlow.addColorStop(0.4, `rgba(252,248,240,${glowAlpha * 0.3})`);
      sunGlow.addColorStop(1, "rgba(245,248,255,0)");
      offCtx.fillStyle = sunGlow;
      offCtx.fillRect(0, 0, W, H);

      offCtx.globalCompositeOperation = "lighter";
      for (const r of rays) {
        r.angle = r.baseAngle + Math.sin(t * 0.6 + r.phase) * 0.04;

        const lifeAlpha = Math.max(0, 1 - ((r.life - 0.5) * 2) ** 2);
        const alpha = lifeAlpha * r.width * 1.2;

        const len = H * 1.5;
        const leftAngle = r.angle - r.width;
        const rightAngle = r.angle + r.width;
        const x1 = sunX + Math.sin(leftAngle) * len;
        const y1 = sunY + Math.cos(leftAngle) * len;
        const x2 = sunX + Math.sin(rightAngle) * len;
        const y2 = sunY + Math.cos(rightAngle) * len;

        const grad = offCtx.createLinearGradient(sunX, sunY, (x1 + x2) / 2, (y1 + y2) / 2);
        const w = r.warmth;
        grad.addColorStop(0, `rgba(255,${(252 - 7 * w)|0},${(245 - 35 * w)|0},${(alpha * 2).toFixed(4)})`);
        grad.addColorStop(0.5, `rgba(${(248 + 7 * w)|0},${(250 - 20 * w)|0},${(255 - 90 * w)|0},${alpha.toFixed(4)})`);
        grad.addColorStop(1, `rgba(${(240 + 15 * w)|0},${(245 - 30 * w)|0},${(255 - 120 * w)|0},0)`);

        offCtx.beginPath();
        offCtx.moveTo(sunX, sunY);
        offCtx.lineTo(x2, y2);
        offCtx.lineTo(x1, y1);
        offCtx.closePath();
        offCtx.fillStyle = grad;
        offCtx.fill();
      }
      offCtx.globalCompositeOperation = "source-over";

      // Blur the offscreen to soften all edges, then composite
      ctx.filter = "blur(6px)";
      ctx.drawImage(offscreen, 0, 0);
      ctx.filter = "none";

      // Dust motes
      for (let i = 0; i < 25; i++) {
        const dist = 30 + Math.random() * W * 0.4;
        const a = (Math.random() - 0.3) * 1.8;
        const dx = sunX + Math.sin(a + t * 0.2 + i * 0.5) * dist;
        const dy = sunY + Math.cos(a + t * 0.2 + i * 0.5) * dist + 40;
        const pr = 0.3 + Math.random() * 0.7;
        const pa = 0.08 * (0.5 + 0.5 * Math.sin(t * 3 + i));
        const dw = Math.random();
        const dr = 248 + 7 * dw, dg = 250 - 5 * dw, db = 255 - 40 * dw;

        ctx.beginPath();
        ctx.arc(dx, dy, pr, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(${dr|0},${dg|0},${db|0},${pa.toFixed(3)})`;
        ctx.fill();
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
