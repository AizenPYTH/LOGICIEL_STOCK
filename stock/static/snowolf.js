/* SNOWOLF · snowolf.js — thème, compteurs, scan réussi, intro. Aucun effet n'attend : la page est utilisable avant. */
(function () {
  var racine = document.documentElement, calme = matchMedia('(prefers-reduced-motion: reduce)');
  // Thème
  document.querySelectorAll('[data-theme-bouton]').forEach(function (b) {
    b.addEventListener('click', function () {
      var t = racine.getAttribute('data-theme') === 'sombre' ? 'clair' : 'sombre';
      var poser = function () { racine.setAttribute('data-theme', t); };
      try { localStorage.setItem('theme', t); } catch (e) { /* stockage coupé */ }
      if (document.startViewTransition && !calme.matches) { document.startViewTransition(poser); } else { poser(); }
    });
  });
  // Compteurs qui défilent : 300 ms, chiffres à chasse fixe (rien ne bouge autour)
  window.compter = function (el, fin) {
    fin = Number(fin);
    if (calme.matches || !(fin > 2)) { return; }
    var debut = performance.now();
    (function pas(t) {
      var p = Math.min(1, Math.max(0, (t - debut) / 300)); p = 1 - Math.pow(1 - p, 4);
      el.textContent = Math.round(fin * p);
      if (p < 1) { requestAnimationFrame(pas); }
    })(debut);
  };
  // Scan réussi : window.scanReussi(champ) ; appelé seul quand un statut de scan passe à « ok »
  window.scanReussi = function (el) { if (!el) { return; } el.classList.remove('scan-reussi'); void el.offsetWidth; el.classList.add('scan-reussi'); };
  document.querySelectorAll('.statut-scan').forEach(function (s) {
    new MutationObserver(function () { if (s.classList.contains('ok')) { window.scanReussi(s.parentNode.querySelector('.champ-scan-ligne')); } }).observe(s, { attributes: true, attributeFilter: ['class'] });
  });
  // Exemples de Wolfy : un clic (ou Entrée) remplit la case
  document.querySelectorAll('.ia-exemples li').forEach(function (li) {
    li.tabIndex = 0; li.setAttribute('role', 'button');
    var choisir = function () { var c = document.getElementById('ia-texte'); if (c && !c.disabled) { c.value = li.textContent.replace(/^«\s*|\s*»$/g, ''); c.focus(); } };
    li.addEventListener('click', choisir);
    li.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); choisir(); } });
  });
  // Intro : une fois par lancement du logiciel (fenêtre WebView2), jamais au changement de page
  try {
    if (document.body.hasAttribute('data-bureau') && !sessionStorage.getItem('intro') && !calme.matches) {
      sessionStorage.setItem('intro', '1');
      var d = document.createElement('div'); d.className = 'intro'; d.innerHTML = '<div><img alt="" src="/static/marque/logo.svg"><strong>SNOWOLF</strong></div>';
      document.body.appendChild(d);
      var finir = function () { d.remove(); };
      setTimeout(finir, 1400); d.addEventListener('pointerdown', finir); document.addEventListener('keydown', finir, { once: true });
    }
  } catch (e) { /* stockage coupé : pas d'intro */ }
})();
