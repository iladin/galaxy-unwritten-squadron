"use strict";
// the same rules as models.py: what a model needs beside the game, and the best measured one that fits
const GAME = 8, SPARE = 1.5, WINDOWS = 5;
const MODELS = [{ name: "Qwen3.5 4B", needs: 3.0, score: 40 }, { name: "Qwen3.5 2B", needs: 1.6, score: 36 }, { name: "Qwen3.5 0.8B", needs: 1.2, score: 35 }, { name: "Qwen3 0.6B", needs: 1.0, score: 30 }];
const $ = id => document.getElementById(id), gb = n => `${+n.toFixed(1)} GB`;
let total = 16;
function draw() {
  const range = $("other");
  range.max = Math.min(24, total - 1);
  const other = +range.value, now = total - other - GAME - SPARE, most = Math.max(now, total - WINDOWS - GAME - SPARE);
  const model = MODELS.find(m => m.needs <= most), fits = model && model.needs <= now;
  const game = Math.min(GAME, total - other), left = total - other - game, load = model ? Math.min(model.needs, left) : 0;
  const parts = [["Windows and programs", other, "#5f7f8d"], ["The game", game, "#f2b84b"], [model ? model.name : "", load, "#86d6f5"], ["Free", left - load, "#0b1a22"]].filter(p => p[1] > 0.05);
  $("bar").replaceChildren(...parts.map(([, n, c]) => { const e = document.createElement("i"); e.style.cssText = `width:${100 * n / total}%;background:${c}${c === "#0b1a22" ? ";color:#a9c0c8" : ""}`; e.textContent = n / total > .08 ? gb(n) : ""; return e; }));
  $("bar").setAttribute("aria-label", parts.map(([t, n]) => `${t} ${gb(n)}`).join(", "));
  $("key").replaceChildren(...parts.map(([t, n, c]) => { const e = document.createElement("span"); e.style.setProperty("--c", c); e.textContent = `${t} ${gb(n)}`; return e; }));
  $("othersay").textContent = gb(other);
  $("say").textContent = !model ? "There is no room for a model beside the game on this PC."
    : fits ? `${model.name} fits. It understood ${model.score} of 40 test orders and needs ${gb(model.needs)}.`
    : `${model.name} fits once you close some programs. It needs ${gb(model.needs)} beside the game, and some memory has to stay free.`;
  document.querySelectorAll("#ram button").forEach(b => b.setAttribute("aria-pressed", +b.textContent.split(" ")[0] === total));
}
$("ram").append(...[8, 16, 32, 64].map(n => { const b = document.createElement("button"); b.type = "button"; b.textContent = `${n} GB`; b.onclick = () => { total = n; draw(); }; return b; }));
$("other").oninput = draw;
draw();
