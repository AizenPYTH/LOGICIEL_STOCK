/* Contrôle à la voix avec Wolfy : on parle, Wolfy comprend, remplit le contrôle, répond à voix haute ;
   « suivant » enregistre et passe à la pièce suivante ; « annule » revient à la précédente. */
(function () {
  'use strict';
  var zone = document.getElementById('wolfy-voix');
  var form = document.getElementById('form-controle');
  if (!zone || !form) { return; }
  var bouton = document.getElementById('wolfy-mains-libres');
  var champ = document.getElementById('wolfy-texte');
  var sortie = document.getElementById('wolfy-reponse');
  var piece = zone.getAttribute('data-piece');
  var Reco = window.SpeechRecognition || window.webkitSpeechRecognition;
  var CLE = 'wolfy-mains-libres';
  var reco = null, actif = false, occupe = false, attente = [], parle = false;

  function afficher(t, alerte) { sortie.textContent = t || ''; sortie.classList.toggle('alerte', !!alerte); }

  function etat() {
    var g = form.querySelector('input[name=grade]:checked');
    var e = form.querySelector('input[name=etat_technique]:checked');
    var a = form.querySelector('input[name=autre]');
    return {
      grade: g ? g.value : '', etat_technique: e ? e.value : 'fonctionnel', autre: a ? a.value : '',
      defauts: Array.prototype.filter.call(form.querySelectorAll('input[name=defaut]'), function (c) { return c.checked; })
        .map(function (c) { return c.value; })
    };
  }

  function remplir(r) {
    var e = form.querySelector('input[name=etat_technique][value="' + r.etat_technique + '"]');
    if (e) { e.checked = true; }
    form.querySelectorAll('input[name=grade]').forEach(function (x) { x.checked = x.value === r.grade; });
    var parfait = form.querySelector('[data-parfait]');
    if (parfait) { parfait.checked = !r.defauts.length && !r.autre; }
    form.querySelectorAll('input[name=defaut]').forEach(function (x) { x.checked = r.defauts.indexOf(x.value) >= 0; });
    var a = form.querySelector('input[name=autre]');
    if (a) { a.value = r.autre || ''; }
    form.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function dire(texte, puis) {
    if (!texte || !window.speechSynthesis) { if (puis) { puis(); } return; }
    try {
      var u = new SpeechSynthesisUtterance(texte);
      u.lang = 'fr-FR'; u.rate = 1.1;
      var voix = speechSynthesis.getVoices().filter(function (v) { return /^fr/i.test(v.lang); })[0];
      if (voix) { u.voice = voix; }
      parle = true;
      if (reco) { try { reco.abort(); } catch (x) { /* rien */ } }   // ne pas s'écouter soi-même
      u.onend = u.onerror = function () { parle = false; if (puis) { puis(); } ecouter(); };
      speechSynthesis.cancel(); speechSynthesis.speak(u);
    } catch (x) { parle = false; if (puis) { puis(); } }
  }

  function envoyer(texte) {
    texte = (texte || '').trim();
    if (!texte) { return; }
    if (occupe) { attente.push(texte); return; }
    occupe = true; zone.classList.add('ia-wolfy-pense');
    afficher('Wolfy réfléchit… « ' + texte + ' »');
    fetch('/controle/voix', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify({ piece: piece, texte: texte, etat: etat() })
    }).then(function (r) { return r.json(); }).then(function (d) {
      occupe = false; zone.classList.remove('ia-wolfy-pense');
      if (!d.ok) { afficher(d.erreur, true); dire(d.erreur); return; }
      remplir(d);
      afficher('Wolfy : ' + d.reponse, !!d.incoherence);
      if (d.annuler) {
        var prec = document.querySelector('.barre-collante a[href*="code="]');
        dire(d.reponse || 'Je reviens au précédent.', function () { if (prec) { location.href = prec.href; } });
        return;
      }
      if (d.suivant) {
        dire(d.reponse, function () { form.requestSubmit ? form.requestSubmit() : form.submit(); });
        return;
      }
      dire(d.reponse);
      if (attente.length) { envoyer(attente.splice(0).join(', ')); }
    }).catch(function () { occupe = false; zone.classList.remove('ia-wolfy-pense'); afficher('Pas de réponse de Wolfy (connexion ?).', true); });
  }

  // ---------- Écoute continue (micro ou casque) ----------
  function ecouter() {
    if (!actif || !Reco || parle) { return; }
    try {
      reco = new Reco();
      reco.lang = 'fr-FR'; reco.continuous = true; reco.interimResults = false;
      reco.onresult = function (e) {
        for (var i = e.resultIndex; i < e.results.length; i++) {
          if (e.results[i].isFinal) { envoyer(e.results[i][0].transcript); }
        }
      };
      reco.onerror = function (e) {
        if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
          arreter();
          afficher('Le micro n\u2019est pas disponible dans cette fenêtre : dictez avec Windows + H dans la case, '
            + 'ou ouvrez cette page dans Edge pour le mode mains libres.', true);
          sansMicro();
        }
      };
      reco.onend = function () { if (actif && !parle) { setTimeout(ecouter, 250); } };
      reco.start();
    } catch (x) { /* déjà en cours */ }
  }
  function demarrer() {
    actif = true; sessionStorage.setItem(CLE, '1');
    bouton.classList.add('ia-ecoute'); zone.classList.add('ia-wolfy-ecoute'); bouton.querySelector('.libelle').textContent = 'Wolfy écoute… (cliquer pour arrêter)'; bouton.querySelector('.wolfy-presence').classList.add('ecoute');
    afficher('Parlez : « grade B, petite tache en haut à gauche, coque parfaite, suivant ».');
    ecouter();
  }
  function arreter() {
    actif = false; sessionStorage.removeItem(CLE);
    bouton.classList.remove('ia-ecoute'); zone.classList.remove('ia-wolfy-ecoute'); bouton.querySelector('.libelle').textContent = 'Wolfy mains libres'; bouton.querySelector('.wolfy-presence').classList.remove('ecoute');
    if (reco) { try { reco.abort(); } catch (x) { /* rien */ } }
  }
  function sansMicro() {
    champ.focus();
    setTimeout(function () {   // Windows doit voir le curseur dans la case avant Windows + H
      champ.focus();
      fetch('/assistant/api/dictee', { method: 'POST', credentials: 'same-origin' }).catch(function () { /* rien */ });
    }, 400);
  }

  bouton.addEventListener('click', function () {
    if (actif) { arreter(); afficher(''); return; }
    if (!Reco) {
      afficher('Dictez dans la case (Windows + H s\u2019ouvre), puis Entrée. Pour le vrai mains libres : cette page dans Edge.');
      sansMicro();
      return;
    }
    demarrer();
  });
  champ.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); var t = champ.value; champ.value = ''; envoyer(t); }
  });
  // La touche Entrée du contrôle (enregistrer) ne doit pas partir pendant qu'on écrit à Wolfy.
  champ.addEventListener('keyup', function (e) { e.stopPropagation(); });
  champ.addEventListener('keypress', function (e) { e.stopPropagation(); });

  if (Reco && sessionStorage.getItem(CLE) === '1') { demarrer(); }   // on reste en mains libres d'une pièce à l'autre
})();
