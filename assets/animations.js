/**
 * BallotChain motion layer: the hero constellation, count-ups and confetti.
 * Everything is dependency-free canvas/CSS; `prefers-reduced-motion` turns the
 * hero into a still frame and skips confetti.
 */

const prefersReduced = () => {
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
};

let hero = null;

/** Animated constellation / data-chain behind the hero. */
export function initHeroCanvas(canvas) {
  stopHeroCanvas();
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const reduced = prefersReduced();
  const state = { canvas, ctx, raf: 0, width: 0, height: 0, dpr: 1, nodes: [], mouse: { x: 0.5, y: 0.5 }, cleanups: [] };
  const palette = ["#5ee7f7", "#8b6cff", "#ff5fd2", "#ffcb6b", "#c7d2ff"];

  const resize = () => {
    const rect = canvas.getBoundingClientRect();
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    state.dpr = ratio;
    state.width = Math.max(300, Math.floor(rect.width));
    state.height = Math.max(300, Math.floor(rect.height));
    canvas.width = Math.floor(state.width * ratio);
    canvas.height = Math.floor(state.height * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    const count = Math.max(18, Math.min(44, Math.round((state.width * state.height) / 26000)));
    state.nodes = Array.from({ length: count }, (_, index) => ({
      x: Math.random() * state.width,
      y: Math.random() * state.height,
      vx: (Math.random() - 0.5) * 0.22,
      vy: (Math.random() - 0.5) * 0.22,
      r: 1.2 + Math.random() * 2.3,
      color: palette[index % palette.length],
      phase: Math.random() * Math.PI * 2,
    }));
    if (reduced) draw(0);
  };

  const draw = (time) => {
    const { width, height, nodes } = state;
    if (!width || !height) return;
    ctx.clearRect(0, 0, width, height);
    const t = time / 1000;
    const offsetX = (state.mouse.x - 0.5) * 18;
    const offsetY = (state.mouse.y - 0.5) * 12;

    for (const node of nodes) {
      if (!reduced) {
        node.x += node.vx;
        node.y += node.vy;
        if (node.x < -20) node.x = width + 20;
        if (node.x > width + 20) node.x = -20;
        if (node.y < -20) node.y = height + 20;
        if (node.y > height + 20) node.y = -20;
      }
    }

    for (let i = 0; i < nodes.length; i += 1) {
      const a = nodes[i];
      const ax = a.x + offsetX * (0.4 + (i % 5) * 0.1);
      const ay = a.y + offsetY * (0.4 + (i % 3) * 0.1);
      for (let j = i + 1; j < nodes.length; j += 1) {
        const b = nodes[j];
        const bx = b.x + offsetX * (0.4 + (j % 5) * 0.1);
        const by = b.y + offsetY * (0.4 + (j % 3) * 0.1);
        const dx = ax - bx;
        const dy = ay - by;
        const distance = Math.hypot(dx, dy);
        if (distance < 148) {
          const alpha = (1 - distance / 148) * 0.24;
          ctx.strokeStyle = i % 3 === 0 ? `rgba(94,231,247,${alpha})` : i % 3 === 1 ? `rgba(139,108,255,${alpha})` : `rgba(255,95,210,${alpha})`;
          ctx.lineWidth = 0.7;
          ctx.beginPath();
          ctx.moveTo(ax, ay);
          ctx.lineTo(bx, by);
          ctx.stroke();
        }
      }
    }

    for (const node of nodes) {
      const nx = node.x + offsetX * (0.4 + (node.r % 3) * 0.1);
      const ny = node.y + offsetY * (0.4 + (node.r % 2) * 0.1);
      const glow = reduced ? 1 : 0.65 + Math.sin(t * 0.9 + node.phase) * 0.35;
      ctx.globalAlpha = 0.9;
      ctx.shadowColor = node.color;
      ctx.shadowBlur = 14;
      ctx.fillStyle = node.color;
      ctx.beginPath();
      ctx.arc(nx, ny, node.r * (0.75 + glow * 0.35), 0, Math.PI * 2);
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.globalAlpha = 1;
      if (!reduced && node.r > 2.5) {
        const ring = 9 + ((t * 24 + node.phase * 9) % 28);
        ctx.strokeStyle = node.color;
        ctx.globalAlpha = Math.max(0, 0.16 - ring / 240);
        ctx.beginPath();
        ctx.arc(nx, ny, ring, 0, Math.PI * 2);
        ctx.stroke();
        ctx.globalAlpha = 1;
      }
    }

    // A luminous data pulse travelling along a soft diagonal.
    if (!reduced) {
      const progress = (t * 0.08) % 1;
      const px = width * 0.08 + progress * width * 0.84;
      const py = height * 0.82 - Math.sin(progress * Math.PI) * height * 0.42;
      const gradient = ctx.createRadialGradient(px, py, 0, px, py, 70);
      gradient.addColorStop(0, "rgba(255,255,255,.28)");
      gradient.addColorStop(0.25, "rgba(94,231,247,.16)");
      gradient.addColorStop(1, "rgba(94,231,247,0)");
      ctx.fillStyle = gradient;
      ctx.beginPath();
      ctx.arc(px, py, 70, 0, Math.PI * 2);
      ctx.fill();
    }
  };

  const loop = (time) => {
    draw(time);
    state.raf = requestAnimationFrame(loop);
  };

  const onResize = () => resize();
  const onPointer = (event) => {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    state.mouse.x = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
    state.mouse.y = Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height));
  };

  resize();
  window.addEventListener("resize", onResize);
  window.addEventListener("pointermove", onPointer, { passive: true });
  state.cleanups.push(() => window.removeEventListener("resize", onResize));
  state.cleanups.push(() => window.removeEventListener("pointermove", onPointer));
  if (reduced) draw(0);
  else state.raf = requestAnimationFrame(loop);
  hero = state;
}

export function stopHeroCanvas() {
  if (!hero) return;
  cancelAnimationFrame(hero.raf);
  for (const cleanup of hero.cleanups) cleanup();
  hero = null;
}

// ─── Counters ───────────────────────────────────────────────────────────────

/** Animate `[data-count]` numbers in a freshly rendered view. */
export function animateCounters(root = document) {
  const elements = root.querySelectorAll("[data-count]");
  if (!elements.length) return;
  const reduced = prefersReduced();
  const format = (value, element) => {
    const suffix = element.dataset.suffix || "";
    const decimals = Number(element.dataset.decimals || 0);
    const fixed = decimals ? value.toFixed(decimals) : String(Math.round(value));
    return `${Number(fixed).toLocaleString("en-US")}${suffix}`;
  };
  elements.forEach((element) => {
    const target = Number(element.dataset.count) || 0;
    if (reduced) {
      element.textContent = format(target, element);
      return;
    }
    const started = performance.now();
    const duration = 950;
    const step = (now) => {
      const progress = Math.min(1, (now - started) / duration);
      const eased = 1 - (1 - progress) ** 3;
      element.textContent = format(target * eased, element);
      if (progress < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
}

// ─── Confetti ───────────────────────────────────────────────────────────────

let confettiRaf = 0;

/** Lightweight celebratory burst for a cast ballot, a sealed block or a declaration. */
export function confetti({ count = 150, duration = 2800 } = {}) {
  if (prefersReduced()) return;
  const canvas = document.getElementById("confetti-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  cancelAnimationFrame(confettiRaf);
  const ratio = Math.min(2, window.devicePixelRatio || 1);
  const width = window.innerWidth;
  const height = window.innerHeight;
  canvas.width = Math.floor(width * ratio);
  canvas.height = Math.floor(height * ratio);
  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);

  const colors = ["#5ee7f7", "#8b6cff", "#ff5fd2", "#ffcb6b", "#f4f2ff", "#7bf1a8"];
  const particles = Array.from({ length: count }, (_, index) => {
    const angle = (Math.PI * 2 * index) / count + Math.random() * 0.6;
    const speed = 4 + Math.random() * 9;
    return {
      x: width / 2 + (Math.random() - 0.5) * 160,
      y: height * 0.46 + (Math.random() - 0.5) * 60,
      vx: Math.cos(angle) * speed,
      vy: Math.sin(angle) * speed - 4,
      size: 4 + Math.random() * 7,
      color: colors[(index + Math.floor(Math.random() * colors.length)) % colors.length],
      rotation: Math.random() * Math.PI,
      spin: (Math.random() - 0.5) * 0.22,
      shape: Math.random() > 0.55 ? "rect" : "circle",
      life: 1,
    };
  });
  const start = performance.now();
  const tick = (now) => {
    const elapsed = now - start;
    ctx.clearRect(0, 0, width, height);
    const fade = Math.max(0, 1 - elapsed / duration);
    for (const particle of particles) {
      particle.vy += 0.18;
      particle.vx *= 0.992;
      particle.x += particle.vx;
      particle.y += particle.vy;
      particle.rotation += particle.spin;
      particle.life = fade;
      ctx.save();
      ctx.globalAlpha = Math.min(1, fade * 1.5);
      ctx.translate(particle.x, particle.y);
      ctx.rotate(particle.rotation);
      ctx.fillStyle = particle.color;
      if (particle.shape === "rect") ctx.fillRect(-particle.size / 2, -particle.size / 4, particle.size, particle.size / 2);
      else {
        ctx.beginPath();
        ctx.arc(0, 0, particle.size / 2.6, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }
    if (elapsed < duration) confettiRaf = requestAnimationFrame(tick);
    else ctx.clearRect(0, 0, width, height);
  };
  confettiRaf = requestAnimationFrame(tick);
}
