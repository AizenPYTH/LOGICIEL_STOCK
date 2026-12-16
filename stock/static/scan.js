/* Page « Scanner » du téléphone Zebra.
 *
 * Le scanner du Zebra (DataWedge, sortie « clavier ») tape le code dans le
 * champ puis la touche Entrée : on envoie alors le code au logiciel.
 * Le champ est en inputmode="none" pour que le clavier virtuel ne cache pas
 * l'écran ; le bouton ⌨ permet de taper un code à la main.
 */
(function () {
  'use strict';

  var MODES = {
    rechercher: "Scannez n'importe quelle étiquette (pièce, bac, Mac, lot) ou un n° de série.",
    ranger: "1. Scannez le BAC.  2. Scannez les pièces que vous y déposez.",
    deplacer: "Scannez l'étiquette du bac à déplacer.",
    sortie: "Scannez les pièces vendues : elles sortent du stock."
  };

  var champ = document.getElementById('scan');
  var form = document.getElementById('form-scan');
  var consigne = document.getElementById('consigne');
  var resultat = document.getElementById('resultat');
  var journal = document.getElementById('journal-scans');
  var boutonClavier = document.getElementById('clavier');
  var panneau = document.getElementById('panneau-deplacer');
  var champEmplacement = document.getElementById('emplacement');

  var mode = localStorage.getItem('scan-mode') || 'rechercher';
  if (!MODES[mode]) { mode = 'rechercher'; }
  var bacActif = sessionStorage.getItem('scan-bac') || '';
  var bacADeplacer = '';
  var enCours = false;
  var minuterie = null;

  // ---------- Sons et vibrations ----------
  var audio = null;
  function son(frequence, duree, delai) {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      var o = audio.createOscillator(), g = audio.createGain();
      o.frequency.value = frequence; o.type = 'square';
      g.gain.value = 0.08;
      o.connect(g); g.connect(audio.destination);
      var t = audio.currentTime + (delai || 0);
      o.start(t); o.stop(t + duree);
    } catch (e) { /* pas de son : tant pis */ }
  }
  function signal(ok) {
    document.body.classList.remove('flash-ok', 'flash-ko');
    void document.body.offsetWidth;
    document.body.classList.add(ok ? 'flash-ok' : 'flash-ko');
    if (ok) { son(1400, 0.08); } else { son(300, 0.15); son(300, 0.15, 0.2); }
    if (navigator.vibrate) { navigator.vibrate(ok ? 40 : [120, 60, 120]); }
  }

  // ---------- Affichage ----------
  function echapper(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function afficherConsigne() {
    var html = echapper(MODES[mode]);
    if (mode === 'ranger') {
      html += bacActif
        ? '<span class="bac-actif">Bac actif : <span class="code">' + echapper(bacActif) + '</span></span>'
        : '<span class="bac-actif">Aucun bac actif : commencez par scanner un bac.</span>';
    }
    consigne.innerHTML = html;
    document.querySelectorAll('[data-mode]').forEach(function (b) {
      b.classList.toggle('actif', b.getAttribute('data-mode') === mode);
    });
  }

  function afficherCarte(ok, message, carte, avertissement) {
    var h = '<div class="fiche-scan ' + (ok ? 'succes' : 'echec') + '">';
    h += '<div class="message-scan">' + echapper(message) + '</div>';
    if (carte) {
      h += '<h3><span class="code">' + echapper(carte.code) + '</span> • ' + echapper(carte.titre || '') + '</h3>';
      if (carte.lignes && carte.lignes.length) {
        h += '<ul>' + carte.lignes.map(function (l) { return '<li>' + echapper(l) + '</li>'; }).join('') + '</ul>';
      }
      if (carte.trace && mode === 'rechercher') {
        h += '<div class="chaine">' + carte.trace.map(function (m, i) {
          return (i ? '<div class="fleche">↓</div>' : '') +
            '<div class="maillon' + (m.code === carte.code ? ' actuel' : '') + '"><strong><span class="code">' +
            echapper(m.code) + '</span> • ' + echapper(m.titre) + '</strong><span>' + echapper(m.texte) + '</span></div>';
        }).join('') + '</div>';
      }
      if (carte.avertissement || avertissement) {
        h += '<p class="avertissement">' + echapper(carte.avertissement || avertissement) + '</p>';
      }
      h += '<div class="actions"><a class="bouton secondaire" href="' + echapper(carte.url) + '">Ouvrir la fiche</a>' +
        '<button type="button" class="secondaire" data-imprimer="' + echapper(carte.code) + '">Réimprimer l\'étiquette</button></div>';
    }
    h += '</div>';
    resultat.innerHTML = h;
  }

  function noter(ok, texte) {
    var li = document.createElement('li');
    li.className = ok ? 'ok' : 'ko';
    var heure = new Date().toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    li.innerHTML = '<span class="quand">' + heure + '</span> ' + echapper(texte);
    journal.insertBefore(li, journal.firstChild);
    while (journal.children.length > 15) { journal.removeChild(journal.lastChild); }
  }

  // ---------- Échanges avec le logiciel ----------
  function envoyer(url, donnees) {
    return fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify(donnees)
    }).then(function (r) {
      return r.json().catch(function () { return { ok: false, message: 'Réponse illisible du logiciel (' + r.status + ')' }; });
    }).catch(function () {
      return { ok: false, message: 'Logiciel injoignable : vérifiez le Wi-Fi et que le PC est allumé.' };
    });
  }

  function traiterCode(code) {
    code = (code || '').trim();
    if (!code || enCours) { return; }
    enCours = true;
    envoyer(window.STOCK.apiScan, { code: code, mode: mode, bac: bacActif }).then(function (r) {
      enCours = false;
      if (!r.ok) {
        signal(false);
        afficherCarte(false, r.message || 'Erreur');
        noter(false, code + ' — ' + (r.message || 'erreur'));
        return;
      }
      signal(true);
      if (r.action === 'bac_actif') {
        bacActif = r.carte.code;
        sessionStorage.setItem('scan-bac', bacActif);
        afficherConsigne();
      }
      if (r.action === 'bac_a_deplacer') {
        bacADeplacer = r.carte.code;
        document.getElementById('bac-a-deplacer').textContent = bacADeplacer +
          (r.carte.emplacement ? ' (actuellement : ' + r.carte.emplacement + ')' : '');
        panneau.hidden = false;
        champEmplacement.value = '';
        champEmplacement.focus();
      }
      afficherCarte(true, r.message, r.carte);
      noter(true, r.message);
    });
  }

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    clearTimeout(minuterie);
    var code = champ.value;
    champ.value = '';
    traiterCode(code);
  });

  // Certains réglages DataWedge terminent par Tabulation au lieu d'Entrée.
  champ.addEventListener('keydown', function (e) {
    if (e.key === 'Tab' && champ.value.trim()) {
      e.preventDefault();
      form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', { cancelable: true }));
    }
  });

  // Lecteur réglé sans suffixe : en mode scanner, on valide après une courte pause.
  champ.addEventListener('input', function () {
    clearTimeout(minuterie);
    if (champ.getAttribute('inputmode') === 'none' && champ.value.trim().length >= 4) {
      minuterie = setTimeout(function () {
        if (champ.value.trim()) {
          form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', { cancelable: true }));
        }
      }, 450);
    }
  });

  // ---------- Modes ----------
  document.querySelectorAll('[data-mode]').forEach(function (b) {
    b.addEventListener('click', function () {
      mode = b.getAttribute('data-mode');
      localStorage.setItem('scan-mode', mode);
      panneau.hidden = true;
      resultat.innerHTML = '';
      afficherConsigne();
      son(900, 0.01); // débloque le son du navigateur dès le premier geste
      champ.focus();
    });
  });

  // ---------- Déplacement de bac ----------
  function fermerPanneau() { panneau.hidden = true; bacADeplacer = ''; champ.focus(); }
  document.getElementById('annuler-deplacement').addEventListener('click', fermerPanneau);
  function validerDeplacement() {
    var emplacement = champEmplacement.value.trim();
    if (!emplacement) { champEmplacement.focus(); return; }
    envoyer(window.STOCK.apiDeplacer, { bac: bacADeplacer, emplacement: emplacement }).then(function (r) {
      signal(!!r.ok);
      afficherCarte(!!r.ok, r.message || 'Erreur', r.carte);
      noter(!!r.ok, r.message || 'erreur');
      if (r.ok) { fermerPanneau(); }
    });
  }
  document.getElementById('valider-deplacement').addEventListener('click', validerDeplacement);
  champEmplacement.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); validerDeplacement(); }
  });

  // ---------- Réimpression ----------
  resultat.addEventListener('click', function (e) {
    var b = e.target.closest('[data-imprimer]');
    if (!b) { return; }
    envoyer(window.STOCK.apiImprimer, { codes: [b.getAttribute('data-imprimer')] }).then(function (r) {
      if (r.ok && r.url) { window.location.href = r.url; return; }
      signal(!!r.ok);
      noter(!!r.ok, r.message || 'erreur');
      if (!r.ok) { afficherCarte(false, r.message || 'Erreur'); }
    });
  });

  // ---------- Clavier et focus ----------
  boutonClavier.addEventListener('click', function () {
    var clavier = champ.getAttribute('inputmode') === 'none';
    champ.setAttribute('inputmode', clavier ? 'text' : 'none');
    boutonClavier.classList.toggle('actif', clavier);
    champ.blur();
    setTimeout(function () { champ.focus(); }, 50);
  });

  function garderFocus() {
    var actif = document.activeElement;
    if (panneau.hidden === false) { return; }
    if (actif && actif !== document.body && actif !== champ &&
        /^(INPUT|TEXTAREA|SELECT)$/.test(actif.tagName)) { return; }
    champ.focus({ preventScroll: true });
  }
  document.addEventListener('click', function (e) {
    if (!e.target.closest('input, textarea, select, a')) { setTimeout(garderFocus, 0); }
  });
  document.addEventListener('visibilitychange', function () { if (!document.hidden) { garderFocus(); } });
  window.addEventListener('focus', garderFocus);

  afficherConsigne();
  champ.focus();
})();
