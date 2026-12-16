/* Outils communs aux pages du PC. */
(function () {
  'use strict';

  // Case « tout cocher » des tableaux.
  document.querySelectorAll('[data-tout-cocher]').forEach(function (maitre) {
    maitre.addEventListener('change', function () {
      var form = maitre.closest('form');
      form.querySelectorAll('input[type=checkbox][name=codes]').forEach(function (c) { c.checked = maitre.checked; });
    });
  });

  // Lecteur USB (douchette) sur le PC : si rien n'a le focus, un scan rapide
  // suivi d'Entrée ouvre directement la fiche, depuis n'importe quelle page.
  // La touche « / » place le curseur dans la recherche.
  var tampon = '', dernier = 0;
  document.addEventListener('keydown', function (e) {
    var cible = e.target;
    if (cible && /^(INPUT|TEXTAREA|SELECT)$/.test(cible.tagName)) { return; }
    if (e.ctrlKey || e.altKey || e.metaKey) { return; }
    var champ = document.querySelector('[data-scan-global]');
    if (e.key === '/' && champ) { e.preventDefault(); champ.focus(); return; }
    var maintenant = Date.now();
    if (maintenant - dernier > 80) { tampon = ''; }
    dernier = maintenant;
    if (e.key === 'Enter') {
      if (tampon.length >= 4 && champ) {
        e.preventDefault();
        champ.value = tampon;
        champ.form.submit();
      }
      tampon = '';
    } else if (e.key.length === 1) {
      tampon += e.key;
    }
  });

  // Boutons « Copier ».
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-copier]');
    if (!b) { return; }
    var texte = b.getAttribute('data-copier');
    var fini = function () {
      var avant = b.innerHTML;
      b.textContent = 'Copié ✓';
      setTimeout(function () { b.innerHTML = avant; }, 1400);
    };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(texte).then(fini, fini);
    } else {
      var t = document.createElement('textarea');
      t.value = texte; document.body.appendChild(t); t.select();
      try { document.execCommand('copy'); } catch (err) { /* rien */ }
      document.body.removeChild(t); fini();
    }
  });

  // Photos (fiche pièce, annonce eBay).
  document.querySelectorAll('[data-envoi-photos]').forEach(function (champ) {
    champ.addEventListener('change', function () {
      if (!champ.files.length || !window.StockPhotos) { return; }
      var zone = champ.closest('[data-photos]');
      var etiquette = champ.closest('label');
      etiquette.classList.add('envoi');
      var texte = etiquette.querySelector('span');
      window.StockPhotos.envoyer(zone.getAttribute('data-url'), champ.files, function (i, n) {
        texte.textContent = 'Envoi ' + i + '/' + n + '…';
      }).then(function (r) {
        if (!r.ok) { alert(r.message || 'Envoi impossible.'); }
        window.location.reload();
      });
    });
  });

  // Connexion eBay : à son retour sur cette page, si l'adresse eBay a été copiée,
  // on la colle et on valide automatiquement (comme EBAY MANAGER avec le presse-papiers).
  var formCode = document.getElementById('form-code-ebay');
  if (formCode && navigator.clipboard && window.isSecureContext) {
    var dejaEssaye = '';
    var essayer = function () {
      navigator.clipboard.readText().then(function (t) {
        t = (t || '').trim();
        if (t && t !== dejaEssaye && /code=v(%5E|\^)/i.test(t)) {
          dejaEssaye = t;
          formCode.querySelector('input[name=adresse]').value = t;
          formCode.submit();
        }
      }).catch(function () { /* lecture refusée : collage manuel */ });
    };
    window.addEventListener('focus', function () { setTimeout(essayer, 250); });
  }

  // États en bas du menu (eBay, imprimante, Zebra), rafraîchis toutes les 10 s.
  var etats = document.getElementById('etat-systeme');
  if (etats) {
    var maj = function () {
      fetch(etats.getAttribute('data-url'), { credentials: 'same-origin' }).then(function (r) { return r.json(); }).then(function (d) {
        var classes = {
          ebay: d.ebay.connecte ? 'ok' : (d.ebay.configure ? 'attente' : ''),
          imprimante: d.imprimante.classe, zebra: d.zebra.classe
        };
        Object.keys(classes).forEach(function (k) {
          document.querySelectorAll('[data-point="' + k + '"]').forEach(function (p) { p.className = 'point ' + classes[k]; });
          document.querySelectorAll('[data-texte="' + k + '"]').forEach(function (s) { s.textContent = d[k].texte; });
        });
      }).catch(function () { /* logiciel arrêté : on garde l'affichage */ });
    };
    setInterval(maj, 10000);
  }
})();
