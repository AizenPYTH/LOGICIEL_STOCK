/* Contrôle à la chaîne : grade, défauts, photos (PC ou téléphone), Entrée = enregistrer et suivant. */
(function () {
  'use strict';
  var form = document.getElementById('form-controle');
  if (!form) { return; }
  var parfait = form.querySelector('[data-parfait]');
  var autre = form.querySelector('input[name=autre]');
  var apercu = form.querySelector('[data-apercu-defaut]');
  var galerie = document.querySelector('[data-galerie-controle]');

  function defauts() { return form.querySelectorAll('input[name=defaut]'); }
  function hs() { var r = form.querySelector('input[name=etat_technique]:checked'); return r && r.value === 'defectueux'; }

  function majApercu() {
    var coches = Array.prototype.filter.call(defauts(), function (c) { return c.checked; });
    var aDefaut = coches.length > 0 || (autre && autre.value.trim());
    if (parfait && aDefaut) { parfait.checked = false; }
    form.querySelector('[data-grade-ligne]').classList.toggle('attenue', hs());
    if (!apercu) { return; }
    if (hs()) { apercu.textContent = 'Annonce « HS pour pièces », avec ses propres photos.'; }
    else if (aDefaut) { apercu.textContent = 'Annonce à part pour cette pièce, avec ses photos : le défaut est écrit dans le titre et la description.'; }
    else { apercu.textContent = 'Parfaite : rejoint l\u2019annonce des pièces identiques (même modèle, couleur et grade), avec une quantité.'; }
  }

  form.addEventListener('change', function (e) {
    if (e.target === parfait && parfait.checked) {
      defauts().forEach(function (c) { c.checked = false; });
      if (autre) { autre.value = ''; }
    }
    majApercu();
  });
  if (autre) { autre.addEventListener('input', majApercu); }
  majApercu();

  form.addEventListener('submit', function (e) {
    if (!hs() && !form.querySelector('input[name=grade]:checked')) {
      e.preventDefault();
      alert('Choisissez le grade : A, B ou C (touches A, B, C).');
    }
  });

  // Raccourcis clavier (hors champ texte) : A/B/C grade, P parfait, H hors service, Entrée enregistrer.
  document.addEventListener('keydown', function (e) {
    var cible = e.target;
    if (cible && (cible.tagName === 'TEXTAREA' || (cible.tagName === 'INPUT' && /text|search|number/.test(cible.type)))) {
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) { return; }
    var t = (e.key || '').toLowerCase();
    if (t === 'a' || t === 'b' || t === 'c') {
      var r = form.querySelector('input[name=grade][value=' + t.toUpperCase() + ']');
      if (r) { r.checked = true; var f = form.querySelector('input[name=etat_technique][value=fonctionnel]'); if (f) { f.checked = true; } majApercu(); e.preventDefault(); }
    } else if (t === 'p' && parfait) {
      parfait.checked = !parfait.checked; parfait.dispatchEvent(new Event('change', { bubbles: true })); e.preventDefault();
    } else if (t === 'h') {
      var h = form.querySelector('input[name=etat_technique][value=defectueux]'); if (h) { h.checked = true; majApercu(); e.preventDefault(); }
    } else if (t === 'enter' && (!cible || cible.tagName !== 'BUTTON' && cible.tagName !== 'A')) {
      e.preventDefault();
      if (form.requestSubmit) { form.requestSubmit(); } else { form.submit(); }
    }
  });

  // Photos : envoi sans quitter la page (les choix en cours restent), et celles prises au téléphone
  // apparaissent toutes seules (la galerie est relue toutes les 4 secondes).
  function retours() {
    galerie.querySelectorAll('input[name=retour]').forEach(function (i) { i.value = location.pathname + location.search; });
  }
  function recharger() {
    return fetch(galerie.getAttribute('data-url'), { credentials: 'same-origin' }).then(function (r) { return r.text(); })
      .then(function (html) {
        var tmp = document.createElement('div'); tmp.innerHTML = html;
        var n = tmp.querySelectorAll('.photo').length;
        if (String(n) !== galerie.getAttribute('data-nombre')) {
          galerie.innerHTML = html; galerie.setAttribute('data-nombre', String(n)); retours();
        }
      }).catch(function () {});
  }
  if (galerie) {
    retours();
    document.addEventListener('change', function (e) {
      var champ = e.target;
      if (!champ.matches || !champ.matches('[data-galerie-controle] input[data-envoi-photos]')) { return; }
      e.stopPropagation();
      if (!champ.files.length || !window.StockPhotos) { return; }
      var etiquette = champ.closest('label'); etiquette.classList.add('envoi');
      var texte = etiquette.querySelector('span');
      window.StockPhotos.envoyer(champ.closest('[data-photos]').getAttribute('data-url'), champ.files, function (i, n) {
        if (texte) { texte.textContent = i + '/' + n + '…'; }
      }).then(function (r) {
        if (!r.ok) { alert(r.message || 'Envoi impossible.'); }
        galerie.setAttribute('data-nombre', '-1');
        recharger();
      });
    }, true);
    setInterval(function () { if (!document.hidden) { recharger(); } }, 4000);
  }
  // Studio photo : Espace sur cette page = photo prise par le téléphone du Studio (mode manuel)
  document.addEventListener('keydown', function (e) {
    if (e.code !== 'Space' || /INPUT|TEXTAREA|SELECT|BUTTON/.test((document.activeElement || {}).tagName || '')) { return; }
    if (!document.querySelector('[data-galerie-controle]')) { return; }
    e.preventDefault();
    fetch('/api/studio/declencheur', { method: 'POST', credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } }).catch(function () {});
  });
})();
