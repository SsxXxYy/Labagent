import { useEffect, useRef } from "react";

interface Drop {
  x: number;
  y: number;
  speed: number;
  length: number;
  opacity: number;
}

interface Splash {
  x: number;
  y: number;
  radius: number;
  opacity: number;
}

const DROP_COUNT = 150;

export default function RainOverlay({ isScrolling = false }: { isScrolling?: boolean }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const scrollingRef = useRef(isScrolling);
  scrollingRef.current = isScrolling;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let drops: Drop[] = [];
    let splashes: Splash[] = [];
    let animId: number;

    const resize = () => {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
    };
    resize();
    window.addEventListener("resize", resize);

    const spawnDrop = (): Drop => ({
      x: Math.random() * canvas.width,
      y: Math.random() * -canvas.height,
      speed: 8 + Math.random() * 14,
      length: 15 + Math.random() * 30,
      opacity: 0.15 + Math.random() * 0.3,
    });

    for (let i = 0; i < DROP_COUNT; i++) {
      const d = spawnDrop();
      d.y = Math.random() * canvas.height;
      drops.push(d);
    }

    const loop = () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      for (const d of drops) {
        // Glow
        ctx.beginPath();
        ctx.moveTo(d.x, d.y);
        ctx.lineTo(d.x, d.y + d.length);
        ctx.strokeStyle = `rgba(200,220,255,${d.opacity * 0.3})`;
        ctx.lineWidth = 3;
        ctx.stroke();

        // Core
        ctx.beginPath();
        ctx.moveTo(d.x, d.y);
        ctx.lineTo(d.x, d.y + d.length);
        const gradient = ctx.createLinearGradient(d.x, d.y, d.x, d.y + d.length);
        gradient.addColorStop(0, `rgba(255,255,255,${d.opacity * 0.9})`);
        gradient.addColorStop(1, `rgba(180,200,255,${d.opacity * 0.2})`);
        ctx.strokeStyle = gradient;
        ctx.lineWidth = 1.5;
        ctx.stroke();

        d.y += d.speed * (scrollingRef.current ? 0.2 : 1);

        if (d.y - d.length > canvas.height) {
          splashes.push({
            x: d.x,
            y: canvas.height,
            radius: 1,
            opacity: d.opacity * 0.8,
          });
          d.x = Math.random() * canvas.width;
          d.y = Math.random() * -80;
          d.speed = 8 + Math.random() * 14;
        }
      }

      splashes = splashes.filter((s) => {
        s.radius += 0.6;
        s.opacity -= 0.015;
        if (s.opacity <= 0) return false;

        ctx.beginPath();
        ctx.arc(s.x, s.y, s.radius, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(200,220,255,${s.opacity})`;
        ctx.lineWidth = 1;
        ctx.stroke();
        return true;
      });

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
