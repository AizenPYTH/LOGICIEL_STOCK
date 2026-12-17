/* Page « Scanner » du téléphone Zebra.
 *
 * Même fonctionnement que la page Zebra d'EBAY MANAGER :
 *  - DataWedge (sortie « clavier ») tape le code dans le champ puis Entrée ;
 *  - sans Entrée, envoi automatique après 120 ms sans nouvelle touche ;
 *  - un même code relu en moins de 0,8 s est ignoré (double déclenchement) ;
 *  - le champ reprend le focus toutes les 0,4 s ;
 *  - signal au PC toutes les 5 s : « Connecté au PC » / « PC déconnecté ».
 * Le champ est en inputmode="none" pour que le clavier virtuel ne cache pas
 * l'écran ; le bouton clavier permet de taper un code à la main.
 *
 * Téléphone ordinaire (sans Zebra) : « Scanner avec l'appareil photo » ouvre l'appareil
 * photo du téléphone (champ fichier : marche en Wi-Fi local, sans HTTPS ni application),
 * la photo est envoyée au PC qui lit le QR code / code-barres, puis le code suit le même
 * chemin qu'un scan du Zebra.
 */
(function () {
  'use strict';

  var ATTENTE_MS = 120;
  var DOUBLON_MS = 800;
  var FOCUS_MS = 400;
  var SIGNAL_MS = 5000;

  var MODES = {
    rechercher: "Scannez une étiquette (pièce, bac, Mac, palette, produit) ou un n° de série : la fiche complète s'affiche.",
    ranger: "1. Scannez le BAC.  2. Scannez les pièces que vous y déposez.",
    deplacer: "Scannez l'étiquette du bac à déplacer, puis indiquez son nouvel emplacement.",
    commande: "Préparer une commande eBay : scannez la pièce que vous prenez dans le bac.",
    sortie: "Sortie hors eBay : scannez les pièces vendues, elles sortent du stock."
  };

  var ICONES = {
    PALETTE: '<path d="M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/>',
    ORDINATEUR: '<path d="M20 16V7a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v9m16 0H4m16 0 1.28 2.55a1 1 0 0 1-.9 1.45H3.62a1 1 0 0 1-.9-1.45L4 16"/>',
    RANGEMENT: '<rect width="20" height="5" x="2" y="3" rx="1"/><path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"/><path d="M10 12h4"/>',
    MACBOOK: '<path d="M20 16V7a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v9m16 0H4m16 0 1.28 2.55a1 1 0 0 1-.9 1.45H3.62a1 1 0 0 1-.9-1.45L4 16"/>',
    LIEU: '<path d="M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0"/><circle cx="12" cy="10" r="3"/>',
    PIECE: '<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>',
    OK: '<path d="M20 6 9 17l-5-5"/>',
    KO: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    PHOTO: '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/>',
    IMPRIMER: '<path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><path d="M6 9V3a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v6"/><rect x="6" y="14" width="12" height="8" rx="1"/>'
  };
  function svg(nom, taille) {
    return '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"' +
      (taille ? ' style="width:' + taille + 'px;height:' + taille + 'px"' : '') + ' aria-hidden="true">' + (ICONES[nom] || ICONES.PIECE) + '</svg>';
  }

  var champ = document.getElementById('scan');
  var form = document.getElementById('form-scan');
  var consigne = document.getElementById('consigne');
  var resultat = document.getElementById('resultat');
  var journal = document.getElementById('journal-scans');
  var boutonClavier = document.getElementById('clavier');
  var panneau = document.getElementById('panneau-deplacer');
  var champEmplacement = document.getElementById('emplacement');
  var prisePhotO = document.getElementById('prise-photo');
  var liaison = document.getElementById('liaison');

  var mode = localStorage.getItem('scan-mode') || 'rechercher';
  if (!MODES[mode]) { mode = 'rechercher'; }
  var bacActif = sessionStorage.getItem('scan-bac') || '';
  var bacADeplacer = '';
  var enCours = false;
  var minuterie = null;
  var dernierCode = '', dernierInstant = 0;
  var nbOk = 0, nbKo = 0;
  var photoPour = null;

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

  var pieceARanger = '';

  function afficherConsigne() {
    var html = echapper(MODES[mode]);
    if (pieceARanger) {
      html = '<span class="bac-actif oui"><span>Scannez le bac où ranger</span><span class="code">' + echapper(pieceARanger) + '</span></span>';
    }
    if (mode === 'ranger') {
      html += bacActif
        ? '<span class="bac-actif oui"><span>Bac actif</span><span class="code">' + echapper(bacActif) + '</span></span>'
        : '<span class="bac-actif">Aucun bac actif : commencez par scanner un bac.</span>';
    }
    consigne.innerHTML = html;
    document.querySelectorAll('[data-mode]').forEach(function (b) {
      b.classList.toggle('actif', b.getAttribute('data-mode') === mode);
    });
  }

  var CLASSES_STATUT = { en_stock: 'ok', reservee: 'attention', vendue: 'gris', rebut: 'danger', integree: 'info', interne: 'violet' };
  var ETATS = { ok: 'Fonctionnel', defectueux: 'Défectueux', absent: 'Absent', non_teste: 'Non testé' };

  function blocEmplacement(carte) {
    var e = carte.emplacement;
    if (carte.type !== 'piece' || !e) { return ''; }
    if (e.bac) {
      return '<div class="emplacement-scan">' + svg('LIEU') + '<div><span class="bac">' + echapper(e.bac) + '</span><span class="lieu">' +
        echapper(e.lieu || 'emplacement non défini') + (e.zone ? ' · zone ' + echapper(e.zone) : '') + '</span></div></div>';
    }
    if (['en_stock', 'interne', 'reservee'].indexOf(carte.statut) >= 0) {
      return '<div class="emplacement-scan vide">' + svg('RANGEMENT') + '<div><span class="bac">À RANGER</span><span class="lieu">Dans aucun bac</span></div></div>';
    }
    return '';
  }

  function afficherCarte(ok, message, carte) {
    var h = '<div class="fiche-scan ' + (ok ? 'succes' : 'echec') + '">';
    h += '<div class="message-scan">' + svg(ok ? 'OK' : 'KO', 17) + '<span>' + echapper(message) + '</span></div>';
    if (carte) {
      h += '<div class="corps-scan">';
      h += '<div class="tete-scan"><div><div class="code-grand">' + echapper(carte.code) + '</div>' +
        '<div class="titre-scan">' + echapper(carte.titre || '') + '</div></div></div>';
      if (carte.type === 'piece') {
        h += '<div class="etiquettes-scan">';
        if (carte.statut_texte) { h += '<span class="badge ' + (CLASSES_STATUT[carte.statut] || '') + '">' + echapper(carte.statut_texte) + '</span>'; }
        if (carte.grade) { h += '<span class="grade ' + echapper(carte.grade) + '">' + echapper(carte.grade) + '</span>'; }
        if (carte.original) { h += '<span class="original">ORIGINAL</span>'; }
        if (carte.annonce) { h += '<span class="badge info">eBay : ' + echapper(carte.annonce) + '</span>'; }
        h += '</div>';
      }
      h += blocEmplacement(carte);
      if (carte.commande) {
        h += '<div class="commande-scan">Commande ' + echapper(carte.commande.id) + (carte.commande.acheteur ? ' — ' + echapper(carte.commande.acheteur) : '') + '</div>';
      }
      if (carte.infos && carte.infos.length) {
        h += '<dl class="infos-scan">' + carte.infos.map(function (x) {
          return '<dt>' + echapper(x[0]) + '</dt><dd>' + echapper(x[1] || '—') + '</dd>';
        }).join('') + '</dl>';
      } else if (carte.lignes && carte.lignes.length) {
        h += '<ul class="lignes-scan">' + carte.lignes.map(function (l) { return '<li>' + echapper(l) + '</li>'; }).join('') + '</ul>';
      }
      if (carte.diagnostic && carte.diagnostic.length) {
        h += '<details class="bloc-scan"><summary>Diagnostic du Mac d\'origine</summary><ul class="diag-scan">' + carte.diagnostic.map(function (d) {
          return '<li><span>' + echapper(d.point) + (d.commentaire ? ' <span class="doux">— ' + echapper(d.commentaire) + '</span>' : '') +
            '</span><span class="badge ' + echapper(d.etat) + '">' + echapper(ETATS[d.etat] || d.etat) + '</span></li>';
        }).join('') + '</ul></details>';
      }
      if (carte.trace) {
        h += '<details class="bloc-scan"><summary>Traçabilité</summary><div class="chaine">' + carte.trace.map(function (m, i) {
          return (i ? '<div class="fleche" aria-hidden="true"><span>↓</span></div>' : '') +
            '<div class="maillon' + (m.code === carte.code ? ' actuel' : '') + '"><span class="pastille">' + svg(ICONES[m.titre] ? m.titre : 'PIECE') +
            '</span><strong><span class="code">' + echapper(m.code) + '</span><span class="type">' + echapper(m.titre) + '</span></strong><span>' +
            echapper(m.texte) + '</span></div>';
        }).join('') + '</div></details>';
      }
      if (carte.historique && carte.historique.length) {
        h += '<details class="bloc-scan"><summary>Historique</summary><ul class="histo-scan">' + carte.historique.map(function (x) {
          return '<li><span class="quand">' + echapper((x.quand || '').slice(5, 16).replace('-', '/')) + '</span><span><strong>' +
            echapper(x.action) + '</strong>' + (x.details ? ' — ' + echapper(x.details) : '') + '</span></li>';
        }).join('') + '</ul></details>';
      }
      if (carte.avertissement) { h += '<p class="avertissement">' + echapper(carte.avertissement) + '</p>'; }
      h += '<div class="actions">';
      if (carte.type === 'piece') {
        if (['en_stock', 'interne', 'reservee'].indexOf(carte.statut) >= 0) {
          h += '<button type="button" class="primaire" data-ranger="' + echapper(carte.code) + '">' + svg('RANGEMENT') + 'Ranger / déplacer</button>';
        }
        h += '<button type="button" class="secondaire" data-photos="' + echapper(carte.code) + '" data-url="' + echapper(carte.url_photos) + '">' +
          svg('PHOTO') + 'Photos' + (carte.photos ? ' (' + carte.photos + ')' : '') + '</button>';
        h += '<button type="button" class="secondaire" data-reimprimer="' + echapper(carte.code) + '">' + svg('IMPRIMER') + 'Réimprimer QR</button>';
      } else {
        h += '<button type="button" class="secondaire" data-imprimer="' + echapper(carte.code) + '">' + svg('IMPRIMER') + 'Étiquette</button>';
      }
      h += '<a class="bouton secondaire" href="' + echapper(carte.url) + '">Fiche complète</a></div></div>';
    }
    h += '</div>';
    resultat.innerHTML = h;
  }

  function noter(ok, texte) {
    if (ok) { nbOk++; } else { nbKo++; }
    document.getElementById('nb-ok').textContent = nbOk;
    document.getElementById('nb-ko').textContent = nbKo;
    var li = document.createElement('li');
    li.className = ok ? 'ok' : 'ko';
    var heure = new Date().toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    li.innerHTML = '<span class="quand">' + heure + '</span><span>' + echapper(texte) + '</span>';
    journal.insertBefore(li, journal.firstChild);
    while (journal.children.length > 20) { journal.removeChild(journal.lastChild); }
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
      majLiaison(false);
      return { ok: false, message: 'Logiciel injoignable : vérifiez le Wi-Fi et que le PC est allumé.' };
    });
  }

  function traiterCode(code) {
    code = (code || '').trim();
    if (!code || enCours) { return; }
    var instant = Date.now();
    if (code === dernierCode && instant - dernierInstant < DOUBLON_MS) { return; }
    dernierCode = code; dernierInstant = instant;
    enCours = true;
    var donnees = { code: code, mode: mode, bac: bacActif };
    if (pieceARanger) {
      donnees = { code: pieceARanger, mode: 'ranger', bac: code.toUpperCase() };
      pieceARanger = '';
      afficherConsigne();
    }
    envoyer(window.STOCK.apiScan, donnees).then(function (r) {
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

  function valider() {
    clearTimeout(minuterie);
    var code = champ.value;
    champ.value = '';
    traiterCode(code);
  }

  form.addEventListener('submit', function (e) { e.preventDefault(); valider(); });

  // Certains réglages DataWedge terminent par Tabulation au lieu d'Entrée.
  champ.addEventListener('keydown', function (e) {
    if (e.key === 'Tab' && champ.value.trim()) { e.preventDefault(); valider(); }
  });

  // Lecteur réglé sans suffixe : en mode scanner, on valide après une courte pause.
  champ.addEventListener('input', function () {
    clearTimeout(minuterie);
    if (champ.getAttribute('inputmode') === 'none' && champ.value.trim().length >= 4) {
      minuterie = setTimeout(function () { if (champ.value.trim()) { valider(); } }, ATTENTE_MS);
    }
  });

  // ---------- Modes ----------
  document.querySelectorAll('[data-mode]').forEach(function (b) {
    b.addEventListener('click', function () {
      mode = b.getAttribute('data-mode');
      pieceARanger = '';
      localStorage.setItem('scan-mode', mode);
      panneau.hidden = true;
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
    var zone = document.getElementById('zone').value.trim();
    envoyer(window.STOCK.apiDeplacer, { bac: bacADeplacer, emplacement: emplacement, zone: zone || null }).then(function (r) {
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

  // ---------- Réimpression et photos ----------
  resultat.addEventListener('click', function (e) {
    var rg = e.target.closest('[data-ranger]');
    if (rg) {
      pieceARanger = rg.getAttribute('data-ranger');
      afficherConsigne();
      son(900, 0.02);
      champ.focus();
      return;
    }
    var ri = e.target.closest('[data-reimprimer]');
    if (ri) {
      ri.disabled = true;
      envoyer(window.STOCK.apiAction, { code: ri.getAttribute('data-reimprimer'), action: 'reimprimer' }).then(function (r) {
        ri.disabled = false;
        signal(!!r.ok);
        noter(!!r.ok, r.message || 'erreur');
        if (r.ok) { ri.innerHTML = svg('OK') + 'Envoyée'; } else { afficherCarte(false, r.message || 'Erreur'); }
      });
      return;
    }
    var b = e.target.closest('[data-imprimer]');
    if (b) {
      envoyer(window.STOCK.apiImprimer, { codes: [b.getAttribute('data-imprimer')] }).then(function (r) {
        if (r.ok && r.url) { window.location.href = r.url; return; }
        signal(!!r.ok);
        noter(!!r.ok, r.message || 'erreur');
        if (!r.ok) { afficherCarte(false, r.message || 'Erreur'); }
      });
      return;
    }
    var p = e.target.closest('[data-photos]');
    if (p) {
      photoPour = { code: p.getAttribute('data-photos'), url: p.getAttribute('data-url'), bouton: p };
      prisePhotO.value = '';
      prisePhotO.click();
    }
  });
  prisePhotO.addEventListener('change', function () {
    if (!photoPour || !prisePhotO.files.length) { return; }
    var cible = photoPour;
    cible.bouton.disabled = true;
    window.StockPhotos.envoyer(cible.url, prisePhotO.files, function (i, n) {
      cible.bouton.textContent = 'Envoi ' + i + '/' + n + '…';
    }).then(function (r) {
      cible.bouton.disabled = false;
      cible.bouton.innerHTML = svg('PHOTO') + 'Photos' + (r.total ? ' (' + r.total + ')' : '');
      signal(!!r.ok);
      noter(!!r.ok, r.message || 'Envoi impossible');
      champ.focus();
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
    if (document.hidden || panneau.hidden === false) { return; }
    var actif = document.activeElement;
    if (actif === champ) { return; }
    if (actif && actif !== document.body && /^(INPUT|TEXTAREA|SELECT)$/.test(actif.tagName)) { return; }
    champ.focus({ preventScroll: true });
  }
  setInterval(garderFocus, FOCUS_MS);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) { garderFocus(); verifierLiaison(); } });

  // ---------- Liaison avec le PC ----------
  function majLiaison(ok) {
    liaison.setAttribute('data-etat', ok ? 'ok' : 'ko');
    liaison.innerHTML = '<i class="point ' + (ok ? 'ok' : 'ko') + '"></i><span>' + (ok ? 'Connecté au PC' : 'PC déconnecté') + '</span>';
  }
  function verifierLiaison() {
    var controle = window.AbortController ? new AbortController() : null;
    var delai = setTimeout(function () { if (controle) { controle.abort(); } }, 4000);
    fetch(window.STOCK.apiStatut, { cache: 'no-store', credentials: 'same-origin', signal: controle ? controle.signal : undefined })
      .then(function (r) { majLiaison(r.ok); })
      .catch(function () { majLiaison(false); })
      .then(function () { clearTimeout(delai); });
  }
  setInterval(verifierLiaison, SIGNAL_MS);
  verifierLiaison();

  // ---------- Téléphone ordinaire : scan par l'appareil photo ----------
  var boutonCamera = document.getElementById('camera');
  var priseQr = document.getElementById('prise-qr');
  var texteCamera = boutonCamera.querySelector('span');

  function choisirCode(codes) {
    signal(true);
    resultat.innerHTML = '<div class="choix-codes"><strong>Plusieurs étiquettes sur la photo : laquelle ?</strong>' +
      codes.map(function (c) {
        return '<button type="button" class="secondaire grand" data-code="' + echapper(c) + '"><span class="code">' + echapper(c) + '</span></button>';
      }).join('') + '</div>';
    resultat.querySelectorAll('[data-code]').forEach(function (b) {
      b.addEventListener('click', function () { traiterCode(b.getAttribute('data-code')); });
    });
  }

  boutonCamera.addEventListener('click', function () {
    if (enCours) { return; }
    priseQr.value = '';
    priseQr.click();
  });
  priseQr.addEventListener('change', function () {
    var fichier = priseQr.files && priseQr.files[0];
    if (!fichier) { return; }
    boutonCamera.disabled = true;
    texteCamera.textContent = 'Lecture du code…';
    var reduction = window.StockPhotos ? window.StockPhotos.reduire(fichier, 2000) : Promise.resolve(fichier);
    reduction.then(function (image) {
      var donnees = new FormData();
      donnees.append('photo', image, 'scan.jpg');
      return fetch(window.STOCK.apiScanPhoto, {
        method: 'POST', body: donnees, credentials: 'same-origin',
        headers: { 'Accept': 'application/json', 'X-Requested-With': 'fetch' }
      }).then(function (r) {
        return r.json().catch(function () { return { ok: false, message: 'Réponse illisible du logiciel (' + r.status + ')' }; });
      });
    }).catch(function () {
      return { ok: false, message: 'Logiciel injoignable : vérifiez le Wi-Fi et que le PC est allumé.' };
    }).then(function (r) {
      boutonCamera.disabled = false;
      texteCamera.textContent = "Scanner avec l'appareil photo";
      if (!r.ok) {
        signal(false);
        afficherCarte(false, r.message || 'Erreur');
        noter(false, r.message || 'Aucun code lu');
        return;
      }
      if (r.codes.length === 1) { traiterCode(r.codes[0]); } else { choisirCode(r.codes); }
    });
  });

  afficherConsigne();
  champ.focus();
})();
