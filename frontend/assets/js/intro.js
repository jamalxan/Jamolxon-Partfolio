/* ============================================================
   OCHILISH INTRO'SI — sessiyadagi birinchi to'liq yuklashda.
   <head> da SINXRON yuklanadi (CSP: inline skript yo'q), shuning uchun
   html.has-intro birinchi kadrdan oldin qo'yiladi: shriftlar, JS va 3D
   beyjik tarmoqdan kelguncha yarim tayyor sahifa ko'rinmaydi.
   Boshqaruv: app.js window.jxIntro.finish() ni chaqiradi; kelmasa —
   6 soniyadan keyin o'zi ochiladi (JS xatosi saytni yopib qo'ymasin).
   JS yo'q / reduced-motion / takroriy kirish → intro umuman chiqmaydi.
   ============================================================ */
(function () {
  var d = document.documentElement, KEY = 'jx-intro';
  try {
    if (sessionStorage.getItem(KEY)) return;
    if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    sessionStorage.setItem(KEY, '1');
  } catch (e) { return; } // storage yopiq (maxfiy rejim cheklovlari) — introsiz

  d.classList.add('has-intro');
  var now = function () { return (window.performance && performance.now) ? performance.now() : Date.now(); };
  var t0 = now(), MIN = 1500, ready = false, out = false, shown = 0, revealCbs = [];

  // harflar shrift yuklangach chiqadi (aks holda zaxira shriftdan "sakrab" almashadi)
  var go = function () { d.classList.add('intro-go'); };
  try { document.fonts.load('900 1em Unbounded').then(go, go); } catch (e) { go(); }
  setTimeout(go, 700);

  function reveal() {
    if (out) return; out = true;
    d.classList.add('intro-out');
    for (var i = 0; i < revealCbs.length; i++) { try { revealCbs[i](); } catch (e) {} }
    setTimeout(function () { d.classList.add('intro-gone'); d.classList.remove('has-intro'); }, 1500);
  }
  // hisoblagich: tayyor bo'lguncha 90 ga sekin yaqinlashadi, tayyor bo'lgach 100 ga yetib, parda ochiladi
  function tick() {
    var t = now() - t0, target = ready ? 100 : 90 * (1 - Math.exp(-t / 1100));
    shown += (target - shown) * (ready ? 0.2 : 0.1);
    if (ready && 100 - shown < 0.8) shown = 100;
    var n = document.getElementById('intro-n'), b = document.getElementById('intro-bar');
    if (n) n.textContent = ('00' + Math.round(shown)).slice(-3);
    if (b) b.style.transform = 'scaleX(' + (shown / 100) + ')';
    if (shown >= 100) setTimeout(reveal, 180); else requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);

  function finish() {
    if (ready) return;
    setTimeout(function () { ready = true; }, Math.max(0, MIN - (now() - t0)));
  }
  setTimeout(finish, 6000);

  window.jxIntro = {
    active: true,
    elapsed: function () { return now() - t0; },
    finish: finish,
    onReveal: function (cb) { if (out) cb(); else revealCbs.push(cb); }
  };
})();
