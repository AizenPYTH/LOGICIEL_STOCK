/* Assistant IA : discussion, cartes de confirmation (OK / Annuler), petit rendu Markdown. */
(function () {
  var zone = document.getElementById('ia');
  if (!zone) { return; }
  var fil = document.getElementById('ia-fil');
  var form = document.getElementById('ia-form');
  var champ = document.getElementById('ia-texte');
  var bouton = document.getElementById('ia-envoyer');
  var depense = document.getElementById('ia-depense');
  var conversation = sessionStorage.getItem('ia-conversation');
  var occupe = false;

  function echapper(t) {
    return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function enLigne(t) {
    t = echapper(t);
    t = t.replace(/`([^`]+)`/g, '<code>$1</code>');
    t = t.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    t = t.replace(/(^|[\s(])_([^_]+)_(?=[\s).,!?]|$)/g, '$1<em>$2</em>');
    // Liens : seulement vers les pages du logiciel (/…)
    t = t.replace(/\[([^\]]+)\]\((\/[^)\s]*)\)/g, '<a href="$2">$1</a>');
    return t;
  }
  function markdown(texte) {
    var lignes = String(texte || '').split('\n'), html = '', i = 0;
    while (i < lignes.length) {
      var l = lignes[i];
      if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lignes.length && /^\s*\|?[\s:-]+\|[\s:|-]*$/.test(lignes[i + 1])) {
        var tete = l.trim().replace(/^\||\|$/g, '').split('|');
        html += '<div class="tableau-conteneur"><table class="tableau compact"><thead><tr>' +
          tete.map(function (c) { return '<th>' + enLigne(c.trim()) + '</th>'; }).join('') + '</tr></thead><tbody>';
        i += 2;
        while (i < lignes.length && /^\s*\|.*\|\s*$/.test(lignes[i])) {
          html += '<tr>' + lignes[i].trim().replace(/^\||\|$/g, '').split('|')
            .map(function (c) { return '<td>' + enLigne(c.trim()) + '</td>'; }).join('') + '</tr>';
          i++;
        }
        html += '</tbody></table></div>';
        continue;
      }
      if (/^\s*([-*•]|\d+\.)\s+/.test(l)) {
        var ordonnee = /^\s*\d+\./.test(l);
        html += ordonnee ? '<ol>' : '<ul>';
        while (i < lignes.length && /^\s*([-*•]|\d+\.)\s+/.test(lignes[i])) {
          html += '<li>' + enLigne(lignes[i].replace(/^\s*([-*•]|\d+\.)\s+/, '')) + '</li>';
          i++;
        }
        html += ordonnee ? '</ol>' : '</ul>';
        continue;
      }
      if (/^#{1,4}\s/.test(l)) { html += '<p><strong>' + enLigne(l.replace(/^#+\s/, '')) + '</strong></p>'; i++; continue; }
      if (!l.trim()) { i++; continue; }
      var para = [];
      while (i < lignes.length && lignes[i].trim() && !/^\s*([-*•]|\d+\.)\s+/.test(lignes[i]) && !/^\s*\|/.test(lignes[i]) && !/^#{1,4}\s/.test(lignes[i])) {
        para.push(enLigne(lignes[i])); i++;
      }
      html += '<p>' + para.join('<br>') + '</p>';
    }
    return html;
  }

  function ajouter(classe, html) {
    var d = document.createElement('div');
    d.className = 'ia-msg ' + classe;
    d.innerHTML = '<div class="ia-bulle">' + html + '</div>';
    fil.appendChild(d);
    fil.scrollTop = fil.scrollHeight;
    sauver();
    return d;
  }
  function sauver() {
    try { sessionStorage.setItem('ia-fil', fil.innerHTML); } catch (e) { /* plein */ }
  }
  function attente(on) {
    occupe = on;
    bouton.disabled = on || zone.getAttribute('data-actif') !== '1';
    if (micro) { micro.disabled = bouton.disabled; }
    var r = document.getElementById('ia-reflechit');
    if (on && !r) {
      r = ajouter('ia-bot', document.getElementById('ia-tete').innerHTML + '<span class="ia-points"><i></i><i></i><i></i></span> Je regarde…');
      r.id = 'ia-reflechit';
    } else if (!on && r) { r.remove(); }
  }

  var NOMS = { lire_base: 'lecture du stock', rechercher: 'recherche', stock_qui_dort: 'stock qui dort',
    bilan_du_jour: 'bilan du jour', pret_a_publier: 'prêt à publier', etat_publication: 'publication eBay',
    corriger_annonces: 'correction des annonces eBay', annuler_correction: 'annulation de la correction',
    concurrence: 'concurrence', analyse_concurrence: 'analyse de la concurrence' };

  function afficher(d) {
    var avant = depense ? parseFloat(depense.textContent) : NaN;
    if (typeof d.depense === 'number' && depense) { depense.textContent = d.depense.toFixed(2); }
    if (!d.ok) { ajouter('ia-bot ia-erreur', echapper(d.erreur || 'Erreur.')); return; }
    var outils = [];
    (d.evenements || []).forEach(function (e) {
      if (e.type === 'outil') { outils.push(NOMS[e.outil] || e.outil); }
      else if (e.type === 'texte') {
        if (outils.length) { ajouter('ia-note', echapper(Array.from(new Set(outils)).join(', '))); outils = []; }
        ajouter('ia-bot', markdown(e.texte));
      } else if (e.type === 'conseil') {
        ajouter('ia-note', echapper(e.texte));
      } else if (e.type === 'action') {
        ajouter('ia-note' + (e.erreur ? ' ia-erreur' : ' ia-ok'), echapper(e.texte));
      }
    });
    if (d.attente) { carte(d.attente); }
    if (typeof d.depense === 'number' && !isNaN(avant) && d.depense - avant >= 0.005) {
      ajouter('ia-note', 'Cette réponse : environ ' + (d.depense - avant).toFixed(2).replace('.', ',') + ' $');
    }
  }

  function carte(a) {
    var d = ajouter('ia-bot ia-confirmer', '<div class="ia-titre-confirmer">À confirmer</div><div class="ia-resume">' +
      echapper(a.resume).replace(/\n/g, '<br>') + '</div><div class="ia-boutons"><button type="button" class="bouton" data-ok="1">OK, fais-le</button>' +
      '<button type="button" class="bouton secondaire" data-ok="0">Annuler</button></div>');
    d.querySelectorAll('button[data-ok]').forEach(function (b) {
      b.addEventListener('click', function () {
        if (occupe) { return; }
        d.querySelectorAll('button').forEach(function (x) { x.disabled = true; });
        b.classList.add('choisi');
        appeler('/assistant/api/confirmer', { conversation: conversation, ok: b.getAttribute('data-ok') === '1' });
      });
    });
  }

  function appeler(url, corps) {
    attente(true);
    return fetch(url, { method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' }, body: JSON.stringify(corps) })
      .then(function (r) { return r.json(); })
      .then(function (d) { attente(false); afficher(d); })
      .catch(function () { attente(false); ajouter('ia-bot ia-erreur', 'Le logiciel ne répond pas : réessayez.'); });
  }

  function nouvelle() {
    return fetch('/assistant/api/nouvelle', { method: 'POST', credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
      .then(function (r) { return r.json(); })
      .then(function (d) { conversation = d.conversation; sessionStorage.setItem('ia-conversation', conversation); });
  }

  function envoyer() {
    var t = champ.value.trim();
    if (!t || occupe) { return; }
    champ.value = '';
    ajouter('ia-moi', echapper(t).replace(/\n/g, '<br>'));
    // Une confirmation restée ouverte est abandonnée par un nouveau message.
    fil.querySelectorAll('.ia-confirmer button:not([disabled])').forEach(function (b) { b.disabled = true; });
    var suite = conversation ? Promise.resolve() : nouvelle();
    suite.then(function () {
      appeler('/assistant/api/message', { conversation: conversation, texte: t }).then(function () {
        var der = fil.lastElementChild;
        if (der && der.classList.contains('ia-erreur') && /expir/i.test(der.textContent)) {
          nouvelle();
        }
      });
    });
  }

  // ---------- Dictée : micro du navigateur si disponible, sinon dictée de Windows (Windows + H) ----------
  var micro = document.getElementById('ia-micro');
  var aide = document.getElementById('ia-dictee');
  var Reco = window.SpeechRecognition || window.webkitSpeechRecognition;
  var reco = null, ecoute = false;
  function info(t) { aide.hidden = !t; aide.textContent = t || ''; }
  function dicteeWindows() {
    champ.focus();
    try { champ.setSelectionRange(champ.value.length, champ.value.length); } catch (x) { /* rien */ }
    // Laisser le temps à Windows de voir le curseur dans la case, sinon « sélectionnez un champ de texte ».
    setTimeout(function () { champ.focus(); fetch('/assistant/api/dictee', { method: 'POST', credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        info(d.windows ? 'Parlez : la dictée de Windows écrit dans la case. Puis Entrée pour envoyer.'
                       : 'Pour dicter : touches Windows + H (sur téléphone, le micro du clavier).');
      })
      .catch(function () { info('Pour dicter : touches Windows + H.'); });
    }, 400);
  }
  function arreter() { ecoute = false; micro.classList.remove('ia-ecoute'); zone.classList.remove('ia-wolfy-ecoute'); if (reco) { try { reco.stop(); } catch (e) { /* déjà fini */ } } }
  micro.addEventListener('click', function () {
    if (ecoute) { arreter(); return; }
    if (!Reco) { dicteeWindows(); return; }
    var avant = champ.value ? champ.value.replace(/\s*$/, ' ') : '';
    var entendu = false;
    reco = new Reco();
    reco.lang = 'fr-FR'; reco.interimResults = true; reco.continuous = true;
    reco.onresult = function (e) {
      entendu = true;
      var t = '';
      for (var i = 0; i < e.results.length; i++) { t += e.results[i][0].transcript; }
      champ.value = avant + t;
    };
    reco.onerror = function (e) {
      arreter();
      if (!entendu && e.error !== 'no-speech' && e.error !== 'aborted') { Reco = null; dicteeWindows(); }
    };
    reco.onend = function () { var etait = ecoute; arreter(); if (etait && entendu) { info('Relisez puis Entrée pour envoyer.'); champ.focus(); } };
    try { reco.start(); ecoute = true; micro.classList.add('ia-ecoute'); zone.classList.add('ia-wolfy-ecoute'); info('Je vous écoute… (cliquez encore sur le micro pour arrêter)'); }
    catch (e) { Reco = null; dicteeWindows(); }
  });

  form.addEventListener('submit', function (e) { e.preventDefault(); arreter(); info(''); envoyer(); });
  champ.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); envoyer(); }
  });
  document.getElementById('ia-nouvelle').addEventListener('click', function () {
    sessionStorage.removeItem('ia-fil');
    conversation = null;
    while (fil.children.length > 1) { fil.removeChild(fil.lastChild); }
    nouvelle();
    champ.focus();
  });

  var garde = sessionStorage.getItem('ia-fil');
  if (garde && conversation) {
    fil.innerHTML = garde;
    fil.querySelectorAll('.ia-confirmer button').forEach(function (b) { b.disabled = true; });
    var r = document.getElementById('ia-reflechit'); if (r) { r.remove(); }
    fil.scrollTop = fil.scrollHeight;
  }
  if (zone.getAttribute('data-actif') === '1') {
    champ.focus();
    // Question posée depuis l'accueil : elle part toute seule ; bouton micro : l'écoute démarre.
    var q = new URLSearchParams(location.search);
    if (q.get('demande') || q.get('micro')) { history.replaceState(null, '', location.pathname); }
    if (q.get('demande')) { champ.value = q.get('demande'); envoyer(); } else if (q.get('micro')) { micro.click(); }
  }
})();
