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

  // Fenêtre du logiciel (exe) : la connexion eBay se fait dans une petite fenêtre eBay
  // et le code est récupéré tout seul, comme dans EBAY MANAGER. Sans la fenêtre
  // (navigateur), le lien ouvre eBay dans un onglet et on colle l'adresse.
  var api = function (nom) {
    return window.pywebview && window.pywebview.api && window.pywebview.api[nom] ? window.pywebview.api[nom] : null;
  };
  var boutonEbay = document.querySelector('[data-connexion-ebay]');
  var formulaireCode = document.getElementById('form-code-ebay');
  if (boutonEbay && formulaireCode) {
    boutonEbay.addEventListener('click', function (e) {
      var connecter = api('connecter_ebay');
      if (!connecter) { formulaireCode.hidden = false; return; }
      e.preventDefault();
      if (boutonEbay.classList.contains('occupe')) { return; }
      var texte = boutonEbay.querySelector('span');
      var avant = texte ? texte.textContent : '';
      boutonEbay.classList.add('occupe');
      if (texte) { texte.textContent = 'Fenêtre eBay ouverte…'; }
      connecter().then(function (r) {
        if (r && r.ok && r.adresse) {
          if (texte) { texte.textContent = 'Connexion…'; }
          formulaireCode.querySelector('input[name=adresse]').value = r.adresse;
          formulaireCode.submit();
          return;
        }
        boutonEbay.classList.remove('occupe');
        if (texte) { texte.textContent = avant; }
        if (r && r.message) { alert(r.message); }
      }).catch(function () {
        boutonEbay.classList.remove('occupe');
        if (texte) { texte.textContent = avant; }
        formulaireCode.hidden = false;
      });
    });
  }
  var boutonDossier = document.querySelector('[data-ouvrir-dossier]');
  if (boutonDossier) {
    var montrerDossier = function () { if (api('ouvrir_dossier_donnees')) { boutonDossier.hidden = false; } };
    montrerDossier();
    window.addEventListener('pywebviewready', montrerDossier);
    boutonDossier.addEventListener('click', function () { var f = api('ouvrir_dossier_donnees'); if (f) { f(); } });
  }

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

  // Nouvelle vente eBay : petite alerte en bas à droite, avec le bac où prendre la pièce.
  var dejaSignalees = {};
  var signalerVentes = function (ventes) {
    if (!ventes || !ventes.length) { return; }
    var zone = document.querySelector('.toasts');
    if (!zone) { zone = document.createElement('div'); zone.className = 'toasts'; document.body.appendChild(zone); }
    var aMarquer = [];
    ventes.forEach(function (v) {
      var cle = v.commande_id + '/' + v.ligne_id;
      if (dejaSignalees[cle]) { return; }
      dejaSignalees[cle] = true;
      aMarquer.push({ commande_id: v.commande_id, ligne_id: v.ligne_id });
      var t = document.createElement('div');
      t.className = 'toast';
      t.setAttribute('role', 'status');
      var titre = document.createElement('strong'); titre.textContent = 'Vendu sur eBay' + (v.montant ? ' · ' + v.montant.replace('.', ',') + ' €' : '');
      var quoi = document.createElement('div'); quoi.textContent = v.titre || 'Article';
      var ou = document.createElement('span'); ou.className = 'sous';
      ou.textContent = v.code ? (v.code + (v.bac_code ? ' — à prendre dans ' + v.bac_code + (v.emplacement ? ' (' + v.emplacement + ')' : '') : ''))
                              : 'Pièce non reliée : à vérifier dans Ventes eBay';
      t.appendChild(titre); t.appendChild(quoi); t.appendChild(ou);
      t.addEventListener('click', function () { window.location.href = '/ventes'; });
      zone.appendChild(t);
      setTimeout(function () { t.remove(); }, 20000);
    });
    if (aMarquer.length) {
      fetch('/api/ventes/vues', { method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ventes: aMarquer }) });
    }
  };

  // Pendant une synchronisation eBay, la page se recharge d'elle-même à la fin.
  var synchroEnCours = !!document.querySelector('[data-synchro-en-cours]');

  // États en bas du menu (eBay, imprimante, Zebra), rafraîchis toutes les 10 s.
  var etats = document.getElementById('etat-systeme');
  if (etats) {
    var maj = function () {
      fetch(etats.getAttribute('data-url'), { credentials: 'same-origin' }).then(function (r) { return r.json(); }).then(function (d) {
        var classes = {
          ebay: d.ebay.classe,
          imprimante: d.imprimante.classe, zebra: d.zebra.classe
        };
        Object.keys(classes).forEach(function (k) {
          document.querySelectorAll('[data-point="' + k + '"]').forEach(function (p) { p.className = 'point ' + classes[k]; });
          document.querySelectorAll('[data-texte="' + k + '"]').forEach(function (s) { s.textContent = d[k].texte; });
        });
        if (window.location.pathname !== '/ventes') { signalerVentes(d.nouvelles_ventes); }
        if (synchroEnCours && d.synchro && !d.synchro.en_cours) { window.location.reload(); }
      }).catch(function () { /* logiciel arrêté : on garde l'affichage */ });
    };
    setInterval(maj, synchroEnCours ? 2500 : 10000);
    setTimeout(maj, 1500);
  }
})();
