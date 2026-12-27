// The moving background on the pages before logging in.
// Lost things float around as grey outlines. A magnifying glass follows the mouse (or a
// finger) and shows them in colour. Anything it finds gets a green tick for a few seconds.
// It is only decoration: it never looks at what is typed in the form.

// Each drawing is on a 64 x 64 square: [colour, shape]. No colour means only a line.
const DRAWINGS = {
  key: [["#e0a82e", "M31 30L53 52l-4 4-4-4-4 4-5-5 4-4L27 34z"], ["#e0a82e", "M21 9a12.5 12.5 0 1 0 .01 0zM20 15a4.5 4.5 0 1 1-.01 0z"]],
  umbrella: [[null, "M32 9V4M32 33v21a5 5 0 0 0 10 0"], ["#d64533", "M6 34a26 26 0 0 1 52 0c-4-4-9-4-13 0c-4-4-9-4-13 0c-4-4-9-4-13 0c-4-4-9-4-13 0z"]],
  phone: [["#2b3442", "M21 5h22a4 4 0 0 1 4 4v46a4 4 0 0 1-4 4H21a4 4 0 0 1-4-4V9a4 4 0 0 1 4-4z"], ["#9fd0f5", "M21 11h22v37H21z"], [null, "M29 53.5h6"]],
  wallet: [["#6f4527", "M8 19L44 9v10z"], ["#9a6238", "M8 19h44a4 4 0 0 1 4 4v27a4 4 0 0 1-4 4H12a4 4 0 0 1-4-4z"], ["#d9a066", "M43 31h13v11H43a5.5 5.5 0 0 1 0-11z"]],
  bottle: [["#1f3a68", "M26 4h12v9H26z"], ["#2f9c91", "M24 13h16l4 8v33a5 5 0 0 1-5 5H25a5 5 0 0 1-5-5V21z"], ["#c9ece8", "M20 30h24v12H20z"]],
  glasses: [[null, "M27 35q5-5 10 0M5 34l-2-8M59 34l2-8"], ["#cfe3f7", "M16 25a11 11 0 1 0 .01 0z"], ["#cfe3f7", "M48 25a11 11 0 1 0 .01 0z"]],
  headphones: [[null, "M12 38v-6a20 20 0 0 1 40 0v6"], ["#7a5bd0", "M8 36h9v19h-5a4 4 0 0 1-4-4z"], ["#7a5bd0", "M47 36h9v15a4 4 0 0 1-4 4h-5z"]],
  notebook: [["#3f7fd0", "M14 6h34a4 4 0 0 1 4 4v44a4 4 0 0 1-4 4H14z"], ["#27538f", "M14 6h7v52h-7z"], ["#ffffff", "M27 16h18v10H27z"]],
  card: [["#ffffff", "M17 6h30a4 4 0 0 1 4 4v44a4 4 0 0 1-4 4H17a4 4 0 0 1-4-4V10a4 4 0 0 1 4-4z"], ["#8fc3f0", "M13 18V10a4 4 0 0 1 4-4h30a4 4 0 0 1 4 4v8z"], [null, "M28 12h8"], ["#f0b48a", "M32 23a6 6 0 1 0 .01 0z"], ["#3f7fd0", "M21 45a11 9 0 0 1 22 0z"], [null, "M22 52h20"]],
  watch: [["#3a3f4b", "M24 4h16l2 15H22z"], ["#3a3f4b", "M22 45h20l-2 15H24z"], ["#ffffff", "M32 17a15 15 0 1 0 .01 0z"], [null, "M32 23v9l6 4"]],
  backpack: [[null, "M25 11V6h14v5"], ["#e5823a", "M13 27a19 17 0 0 1 38 0v27a4 4 0 0 1-4 4H17a4 4 0 0 1-4-4z"], ["#f6b57f", "M20 38h24v13H20z"], [null, "M22 26h20"]],
  calculator: [["#3a3f4b", "M17 5h30a4 4 0 0 1 4 4v46a4 4 0 0 1-4 4H17a4 4 0 0 1-4-4V9a4 4 0 0 1 4-4z"], ["#c5dcb0", "M19 11h26v11H19z"], ["#ffffff", "M19 28h6v6h-6zM29 28h6v6h-6zM39 28h6v6h-6zM19 38h6v6h-6zM29 38h6v6h-6zM39 38h6v6h-6zM19 48h6v6h-6zM29 48h6v6h-6zM39 48h6v6h-6z"]],
};

const PAGE = "#f3f4f6", LINE = "#b4bac4", INK = "#1f2937", GREEN = "#1f9d55";
const FOUND_FOR = 5000; // how long something stays found, in milliseconds
const kinds = Object.values(DRAWINGS).map((parts) => parts.map(([colour, shape]) => [colour, new Path2D(shape)]));

const canvas = document.getElementById("lost-items");
const pen = canvas.getContext("2d");
const card = document.querySelector(".front-card");
const calm = matchMedia("(prefers-reduced-motion: reduce)"); // some people get dizzy from moving things

let width, height, items = [];
const glass = { x: 0, y: 0, size: 80 };
let mouse = null, mouseMoved = -Infinity, aim = null, aimUntil = 0, last = 0;

function setUp() {
  const sharp = Math.min(devicePixelRatio || 1, 2);
  width = innerWidth;
  height = innerHeight;
  canvas.width = width * sharp;
  canvas.height = height * sharp;
  pen.setTransform(sharp, 0, 0, sharp, 0, 0);
  pen.lineJoin = pen.lineCap = "round";
  glass.size = width < 600 ? 56 : 80;

  // One thing in each square of a grid, a bit out of place, so they spread evenly
  const gap = width < 600 ? 120 : 165;
  const across = Math.ceil(width / gap), down = Math.ceil(height / gap);
  items = [];
  for (let row = 0; row < down; row++) {
    for (let column = 0; column < across; column++) {
      items.push({
        parts: kinds[(column * 5 + row * 7) % kinds.length],
        x: (column + 0.3 + Math.random() * 0.4) * (width / across),
        y: (row + 0.3 + Math.random() * 0.4) * (height / down),
        size: (width < 600 ? 46 : 58) + Math.random() * 18,
        turn: Math.random() * 0.8 - 0.4,
        spin: 0,
        dx: Math.random() * 12 - 6,
        dy: Math.random() * 12 - 6,
        found: -Infinity,
      });
    }
  }
}

function underCard(x, y) {
  const box = card.getBoundingClientRect();
  return x > box.left && x < box.right && y > box.top && y < box.bottom;
}

function draw(item, inColour) {
  pen.save();
  pen.translate(item.x, item.y);
  pen.rotate(item.turn + item.spin);
  pen.scale(item.size / 64, item.size / 64);
  pen.translate(-32, -32);
  pen.lineWidth = 2.4;
  pen.strokeStyle = inColour ? INK : LINE;
  for (const [colour, shape] of item.parts) {
    if (colour) {
      pen.fillStyle = inColour ? colour : PAGE;
      pen.fill(shape, "evenodd");
    }
    pen.stroke(shape);
  }
  pen.restore();
}

function drawTick(item, age) {
  const grow = calm.matches ? 1 : Math.min(1, age / 180);
  pen.save();
  pen.translate(item.x + item.size * 0.42, item.y - item.size * 0.42);
  pen.scale(grow, grow);
  pen.beginPath();
  pen.arc(0, 0, 12, 0, Math.PI * 2);
  pen.fillStyle = GREEN;
  pen.fill();
  pen.lineWidth = 2.6;
  pen.strokeStyle = "#fff";
  pen.stroke(new Path2D("M-5 0.5L-1.5 4L5-3.5"));
  pen.restore();
}

function drawGlass() {
  const { x, y, size } = glass;
  pen.save();
  pen.beginPath();
  pen.arc(x, y, size, 0, Math.PI * 2);
  pen.fillStyle = "#fff";
  pen.fill();
  pen.clip();
  pen.translate(x, y);
  pen.scale(1.25, 1.25); // things look bigger through the glass
  pen.translate(-x, -y);
  for (const item of items) if (Math.hypot(item.x - x, item.y - y) < size + item.size) draw(item, true);
  pen.restore();

  const edge = size * Math.SQRT1_2;
  pen.strokeStyle = INK;
  pen.lineWidth = 13;
  pen.beginPath();
  pen.moveTo(x + edge + 6, y + edge + 6);
  pen.lineTo(x + edge + size * 0.62, y + edge + size * 0.62);
  pen.stroke();
  pen.lineWidth = 6;
  pen.beginPath();
  pen.arc(x, y, size, 0, Math.PI * 2);
  pen.stroke();
}

function moveGlass(now, seconds) {
  const following = mouse && !underCard(mouse.x, mouse.y) && (calm.matches || now - mouseMoved < 2500);
  if (following) {
    aim = null;
    glass.x += (mouse.x - glass.x) * Math.min(1, seconds * 14);
    glass.y += (mouse.y - glass.y) * Math.min(1, seconds * 14);
  } else if (!calm.matches) {
    // Nobody is moving the mouse, so it goes looking by itself
    if (!aim || now > aimUntil) {
      const lost = items.filter((item) => now - item.found > FOUND_FOR && !underCard(item.x, item.y)
        && item.x > 40 && item.x < width - 40 && item.y > 40 && item.y < height - 40);
      aim = lost[Math.floor(Math.random() * lost.length)] || null;
      aimUntil = now + 3600;
    }
    if (aim) {
      glass.x += (aim.x - glass.x) * Math.min(1, seconds * 1.6);
      glass.y += (aim.y - glass.y) * Math.min(1, seconds * 1.6);
    }
  }
}

function frame(now) {
  const seconds = Math.min(0.05, (now - last) / 1000);
  last = now;
  moveGlass(now, seconds);

  pen.clearRect(0, 0, width, height);
  for (const item of items) {
    if (!calm.matches) {
      item.x += item.dx * seconds;
      item.y += item.dy * seconds;
      if (item.x < -50) item.x = width + 50; else if (item.x > width + 50) item.x = -50;
      if (item.y < -50) item.y = height + 50; else if (item.y > height + 50) item.y = -50;
      item.spin *= Math.pow(0.04, seconds);
    }
    if (Math.hypot(item.x - glass.x, item.y - glass.y) < glass.size * 0.45) item.found = now;
    draw(item, now - item.found < FOUND_FOR);
  }
  drawGlass();
  for (const item of items) {
    item.since = now - item.found < FOUND_FOR ? (item.since ?? now) : undefined;
    if (item.since !== undefined) drawTick(item, now - item.since);
  }
  requestAnimationFrame(frame); // the browser stops calling this while the tab is hidden
}

addEventListener("pointermove", (event) => {
  mouse = { x: event.clientX, y: event.clientY };
  mouseMoved = performance.now();
}, { passive: true });

addEventListener("pointerdown", (event) => {
  // Clicking something makes it spin
  if (calm.matches || underCard(event.clientX, event.clientY)) return;
  mouse = { x: event.clientX, y: event.clientY };
  mouseMoved = performance.now();
  for (const item of items) if (Math.hypot(item.x - mouse.x, item.y - mouse.y) < item.size) item.spin = Math.PI * 2;
}, { passive: true });

let resizing;
addEventListener("resize", () => {
  if (innerWidth === width && Math.abs(innerHeight - height) < 120) return; // a phone's keyboard or address bar
  clearTimeout(resizing);
  resizing = setTimeout(setUp, 150);
});

setUp();
glass.x = width * 0.18;
glass.y = height * 0.3;
requestAnimationFrame((now) => { last = now; frame(now); });
