import { useEffect, useRef } from "react";

interface Star {
  x: number;
  y: number;
  r: number;
  opacity: number;
  phase: number;
  freq: number;
  color: [number, number, number];
  crossGlow: boolean;
}

interface ShootingStar {
  x: number;
  y: number;
  vx: number;
  vy: number;
  life: number;
  tailLen: number;
  color: [number, number, number];
}

const BAND_STARS = 1200;
const SCATTER_STARS = 500;

const PALETTE: [number, number, number][] = [
  [255, 255, 255],
  [255, 248, 230],
  [255, 242, 215],
  [255, 235, 200],
  [255, 225, 185],
  [255, 215, 170],
  [210, 225, 255],
  [190, 210, 255],
  [170, 195, 255],
];

export default function NightOverlay({ isScrolling = false }: { isScrolling?: boolean }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const scrollingRef = useRef(false);
  scrollingRef.current = isScrolling;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let stars: Star[] = [];
    let shooters: ShootingStar[] = [];
    let nextShooter = 0;
    let animId: number;
    let t = 0;

    const resize = () => {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
    };
    resize();
    window.addEventListener("resize", resize);

    const W = canvas.width;
    const H = canvas.height;

    // Random band direction
    const bandAngle = Math.random() * Math.PI;
    const bandDX = Math.cos(bandAngle);
    const bandDY = Math.sin(bandAngle);
    const perpDX = -bandDY; // perpendicular
    const perpDY = bandDX;

    const makeStar = (x: number, y: number, r: number, opacity: number): Star => ({
      x,
      y,
      r,
      opacity,
      phase: Math.random() * Math.PI * 2,
      freq: 1.0 + Math.random() * 3.5,
      color: PALETTE[Math.floor(Math.random() * PALETTE.length)],
      crossGlow: r > 0.8 && Math.random() > 0.8,
    });

    // Band line through screen center + random offset
    const bandCenterX = W * 0.3 + Math.random() * W * 0.4;
    const bandCenterY = H * 0.3 + Math.random() * H * 0.4;

    for (let i = 0; i < BAND_STARS; i++) {
      const dist = (Math.random() - 0.5) * Math.sqrt(W * W + H * H);
      const cx = bandCenterX + dist * bandDX;
      const cy = bandCenterY + dist * bandDY;
      const spread = (Math.random() + Math.random() + Math.random()) / 3;
      const offset = (spread - 0.5) * 2 * H * 0.12;
      const x = cx + offset * perpDX;
      const y = cy + offset * perpDY;
      stars.push(makeStar(x, Math.max(0, Math.min(H, y)), 0.2 + Math.random() * 1.0, 0.75 + Math.random() * 0.25));
    }

    for (let i = 0; i < SCATTER_STARS; i++) {
      stars.push(makeStar(Math.random() * W, Math.random() * H, 0.6 + Math.random() * 1.8, 0.4 + Math.random() * 0.5));
    }

    const spawnShooter = () => {
      const fromLeft = Math.random() > 0.5;
      const x = fromLeft ? Math.random() * W * 0.3 : W - Math.random() * W * 0.3;
      const y = Math.random() * H * 0.4;
      const speed = 5 + Math.random() * 6;
      const angle = (fromLeft ? -1 : 1) * (0.3 + Math.random() * 0.5);
      shooters.push({
        x,
        y,
        vx: Math.cos(angle) * speed * (fromLeft ? 1 : -1),
        vy: Math.sin(angle) * speed,
        life: 0,
        tailLen: 60 + Math.random() * 80,
        color: [220, 230, 255],
      });
    };

    const loop = () => {
      ctx.clearRect(0, 0, W, H);
      const dt = scrollingRef.current ? 0.06 : 0.014; // scroll: faster time, no phase jump
      t += dt;

      for (const s of stars) {
        const twinkle = 0.35 + 0.65 * Math.sin(t * s.freq + s.phase);
        const alpha = s.opacity * (0.5 + twinkle * 0.5);
        const [r, g, b] = s.color;

        if (s.crossGlow) {
          const crossLen = s.r * 4;
          const w = s.r * 0.5;
          const glowAlpha = alpha * 0.5;
          const coreAlpha = alpha * 0.9;

          const gradH = ctx.createLinearGradient(s.x - crossLen, s.y, s.x + crossLen, s.y);
          gradH.addColorStop(0, `rgba(${r},${g},${b},0)`);
          gradH.addColorStop(0.25, `rgba(${r},${g},${b},${glowAlpha.toFixed(3)})`);
          gradH.addColorStop(0.5, `rgba(${r},${g},${b},${coreAlpha.toFixed(3)})`);
          gradH.addColorStop(0.75, `rgba(${r},${g},${b},${glowAlpha.toFixed(3)})`);
          gradH.addColorStop(1, `rgba(${r},${g},${b},0)`);
          ctx.fillStyle = gradH;
          ctx.fillRect(s.x - crossLen, s.y - w, crossLen * 2, w * 2);

          const gradV = ctx.createLinearGradient(s.x, s.y - crossLen, s.x, s.y + crossLen);
          gradV.addColorStop(0, `rgba(${r},${g},${b},0)`);
          gradV.addColorStop(0.25, `rgba(${r},${g},${b},${glowAlpha.toFixed(3)})`);
          gradV.addColorStop(0.5, `rgba(${r},${g},${b},${coreAlpha.toFixed(3)})`);
          gradV.addColorStop(0.75, `rgba(${r},${g},${b},${glowAlpha.toFixed(3)})`);
          gradV.addColorStop(1, `rgba(${r},${g},${b},0)`);
          ctx.fillStyle = gradV;
          ctx.fillRect(s.x - w, s.y - crossLen, w * 2, crossLen * 2);
        } else {
          const blurR = s.r * 1.1;
          const grad = ctx.createRadialGradient(s.x, s.y, 0, s.x, s.y, blurR);
          grad.addColorStop(0, `rgba(${r},${g},${b},${alpha.toFixed(3)})`);
          grad.addColorStop(1, `rgba(${r},${g},${b},0)`);
          ctx.beginPath();
          ctx.arc(s.x, s.y, blurR, 0, Math.PI * 2);
          ctx.fillStyle = grad;
          ctx.fill();
        }
      }

      // Shooting stars
      for (const sh of shooters) {
        sh.x += sh.vx;
        sh.y += sh.vy;
        sh.life += 0.006;
        const tailX = sh.x - sh.vx * (sh.tailLen / 20);
        const tailY = sh.y - sh.vy * (sh.tailLen / 20);
        const headAlpha = 1 - sh.life;
        const grad = ctx.createLinearGradient(tailX, tailY, sh.x, sh.y);
        grad.addColorStop(0, `rgba(${sh.color[0]},${sh.color[1]},${sh.color[2]},0)`);
        grad.addColorStop(0.4, `rgba(${sh.color[0]},${sh.color[1]},${sh.color[2]},${(headAlpha * 0.3).toFixed(3)})`);
        grad.addColorStop(1, `rgba(255,255,255,${headAlpha.toFixed(3)})`);
        ctx.beginPath();
        ctx.moveTo(tailX, tailY);
        ctx.lineTo(sh.x, sh.y);
        ctx.strokeStyle = grad;
        ctx.lineWidth = 1.5;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(sh.x, sh.y, 1.5, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(255,255,255,${headAlpha.toFixed(3)})`;
        ctx.fill();
      }
      shooters = shooters.filter((sh) => sh.life < 1 && sh.x > -100 && sh.x < W + 100 && sh.y < H + 100);

      // Spawn sporadic shooter
      nextShooter--;
      if (nextShooter <= 0 && shooters.length < 2) {
        spawnShooter();
        nextShooter = 150 + Math.floor(Math.random() * 150);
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
