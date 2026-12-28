/* Outils communs aux pages du PC. */
(function () {
  'use strict';

  // Case « tout cocher » des tableaux (data-tout-cocher="nom des cases", « codes » par défaut).
  // (délégué : marche aussi après une recherche pendant la frappe)
  document.addEventListener('change', function (e) {
    var maitre = e.target.closest && e.target.closest('[data-tout-cocher]');
    if (!maitre) { return; }
    (function () {
      var form = maitre.closest('form');
      var nom = maitre.getAttribute('data-tout-cocher') || 'codes';
      form.querySelectorAll('input[type=checkbox][name="' + nom + '"]').forEach(function (c) {
        if (!c.disabled) { c.checked = maitre.checked; }
      });
    })();
  });

  // Revue eBay : compteur de caractères de chaque titre.
  document.querySelectorAll('.revue-titre .champ-titre').forEach(function (champ) {
    var compte = champ.parentNode.querySelector('.compte-titre');
    champ.addEventListener('input', function () {
      compte.textContent = champ.value.length;
      compte.style.color = champ.value.length > 80 ? 'var(--danger)' : '';
    });
  });

  // Atelier d'annonces : cocher un groupe d'un clic (prêtes, toutes, aucune, un type, une référence, un grade).
  // Un groupe déjà entièrement coché se décoche au second clic. Les lignes masquées par le filtre restent intactes.
  var atelier = document.getElementById('atelier-annonces');
  if (atelier) {
    var cases = function () { return Array.prototype.slice.call(atelier.querySelectorAll('input[type=checkbox][name=publier]')); };
    var compteur = atelier.querySelector('[data-compte-coches]');
    var compter = function () {
      if (!compteur) { return; }
      var n = cases().filter(function (c) { return c.checked; }).length;
      compteur.textContent = n ? n + ' cochée' + (n > 1 ? 's' : '') : 'aucune cochée';
    };
    atelier.querySelectorAll('[data-cocher-groupe]').forEach(function (b) {
      b.addEventListener('click', function () {
        var g = b.getAttribute('data-cocher-groupe');
        var visibles = cases().filter(function (c) { return c.closest('tr').style.display !== 'none'; });
        if (g === 'toutes' || g === 'aucune') {
          visibles.forEach(function (c) { c.checked = g === 'toutes'; });
        } else {
          var dans = visibles.filter(function (c) {
            return (' ' + (c.closest('tr').getAttribute('data-groupes') || '') + ' ').indexOf(' ' + g + ' ') >= 0;
          });
          var tous = dans.length && dans.every(function (c) { return c.checked; });
          if (g === 'pretes') { visibles.forEach(function (c) { c.checked = false; }); }
          dans.forEach(function (c) { c.checked = !tous; });
        }
        atelier.querySelectorAll('[data-cocher-groupe]').forEach(function (x) { x.classList.toggle('actif', x === b && g !== 'aucune'); });
        compter();
      });
    });
    atelier.addEventListener('change', function (e) { if (e.target.name === 'publier' || e.target.hasAttribute('data-tout-cocher')) { compter(); } });
    compter();
  }

  // Modification groupée : n'afficher que les réglages de la modification choisie.
  document.querySelectorAll('[data-choix-groupe]').forEach(function (choix) {
    var zone = choix.closest('.panneau-groupe') || document;
    var montrer = function () {
      zone.querySelectorAll('.parametres-groupe').forEach(function (p) {
        p.hidden = p.getAttribute('data-pour') !== choix.value;
      });
    };
    choix.addEventListener('change', montrer);
    montrer();
  });

  // Fiche commerciale : insérer un champ {…} à l'endroit du curseur de la description.
  document.querySelectorAll('[data-inserer]').forEach(function (b) {
    b.addEventListener('click', function () {
      var zone = document.querySelector('.editeur-fiche');
      if (!zone) { return; }
      var t = b.getAttribute('data-inserer');
      var debut = zone.selectionStart || 0, fin = zone.selectionEnd || 0;
      zone.value = zone.value.slice(0, debut) + t + zone.value.slice(fin);
      zone.focus();
      zone.selectionStart = zone.selectionEnd = debut + t.length;
    });
  });

  // Nom des fichiers choisis dans une zone de dépôt.
  document.querySelectorAll('input[type=file][data-nom-fichiers]').forEach(function (champ) {
    champ.addEventListener('change', function () {
      var zone = champ.closest('.depot');
      var texte = zone && zone.querySelector('small');
      if (texte && champ.files.length) {
        texte.textContent = '✓ ' + Array.prototype.map.call(champ.files, function (f) { return f.name; }).join(', ')
          + (champ.hasAttribute('data-depot-principal') ? ' — prêt : cliquez sur « Analyser la liste »' : '');
        zone.classList.add('survol', 'rempli');
        zone.classList.remove('a-remplir');
        var message = document.querySelector('[data-reception-message]');
        if (message) { message.hidden = true; }
      }
    });
  });

  // ---------- Réception : rien à lire ? on le dit tout de suite, près du bouton ----------
  var formReception = document.querySelector('form[data-reception]');
  if (formReception) {
    formReception.addEventListener('submit', function (e) {
      var val = function (nom) { var x = formReception.querySelector('[name="' + nom + '"]'); return x ? x : null; };
      var aFichier = function (nom) { var x = val(nom); return !!(x && x.files && x.files.length); };
      var texte = val('texte') && val('texte').value.trim();
      var fournisseur = val('fournisseur') ? val('fournisseur').value.trim() : 'palette existante';
      var message = formReception.querySelector('[data-reception-message]');
      if (texte && !fournisseur && !aFichier('liste')) {
        // Liste tapée mais fournisseur oublié : on le dit avant l'envoi, la liste reste là.
        e.preventDefault();
        e.stopImmediatePropagation();
        if (message) { message.hidden = false; message.textContent = 'Indiquez le fournisseur de la palette (votre liste est gardée).'; }
        var champF = val('fournisseur');
        if (champF) { champF.style.borderColor = 'var(--danger)'; champF.focus(); champF.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
        return;
      }
      if (!texte && !aFichier('liste') && !aFichier('documents') && !fournisseur) {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (message) {
          message.hidden = false;
          message.textContent = 'Rien à analyser : choisissez la facture (ou la liste) dans « Facture ou liste du fournisseur », '
            + 'ou collez la liste, puis cliquez à nouveau sur « Analyser la liste ».';
        }
        var zone = formReception.querySelector('.depot-principal');
        if (zone) { zone.scrollIntoView({ behavior: 'smooth', block: 'center' }); zone.classList.add('a-remplir'); }
      }
    }, true);
  }

  // ---------- Supprimer une photo : tout de suite, sans question ni rechargement (la page reste où elle est) ----------
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!f.matches || !f.matches('form[data-supprimer-photo]')) { return; }
    e.preventDefault();
    e.stopImmediatePropagation();
    var bloc = f.closest('.photo');
    if (bloc) { bloc.style.opacity = '.35'; bloc.style.pointerEvents = 'none'; }
    fetch(f.action, { method: 'POST', body: new FormData(f), credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) {
        if (!r.ok) { throw new Error(); }
        if (bloc) { bloc.remove(); }
        var g = document.querySelector('[data-galerie-controle]');
        if (g && g.dataset.nombre) { g.dataset.nombre = Math.max(0, (+g.dataset.nombre) - 1); }
      })
      .catch(function () { if (bloc) { bloc.style.opacity = ''; bloc.style.pointerEvents = ''; } alert("La photo n'a pas pu être supprimée."); });
  }, true);

  // ---------- Glisser-déposer un fichier ----------
  // Lâché sur une zone de dépôt : il remplit son champ. Lâché ailleurs : jamais ouvert à la place
  // du logiciel ; sur une page qui a une zone principale (réception), il va dans cette zone.
  function deposer(champ, fichiers) {
    if (!champ || !fichiers || !fichiers.length) { return; }
    try {
      var dt = new DataTransfer();
      Array.prototype.slice.call(fichiers, 0, champ.multiple ? fichiers.length : 1).forEach(function (f) { dt.items.add(f); });
      champ.files = dt.files;
    } catch (err) { return; }
    champ.dispatchEvent(new Event('change', { bubbles: true }));
  }
  function avecFichiers(e) {
    return e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') !== -1;
  }
  document.querySelectorAll('.depot').forEach(function (zone) {
    var champ = zone.querySelector('input[type=file]');
    if (!champ) { return; }
    ['dragenter', 'dragover'].forEach(function (nom) {
      zone.addEventListener(nom, function (e) {
        if (!avecFichiers(e)) { return; }
        e.preventDefault(); e.stopPropagation(); zone.classList.add('survol');
      });
    });
    zone.addEventListener('dragleave', function (e) {
      if (!zone.contains(e.relatedTarget) && !zone.classList.contains('rempli')) { zone.classList.remove('survol'); }
    });
    zone.addEventListener('drop', function (e) {
      if (!avecFichiers(e)) { return; }
      e.preventDefault(); e.stopPropagation();
      deposer(champ, e.dataTransfer.files);
    });
  });
  window.addEventListener('dragover', function (e) { if (avecFichiers(e)) { e.preventDefault(); } });
  window.addEventListener('drop', function (e) {
    if (e.defaultPrevented || !avecFichiers(e)) { return; }
    e.preventDefault();
    deposer(document.querySelector('input[type=file][data-depot-principal]'), e.dataTransfer.files);
  });

  // Page qui se met à jour seule (file d'impression en cours).
  var rafraichir = document.querySelector('[data-rafraichir]');
  if (rafraichir && parseInt(rafraichir.getAttribute('data-rafraichir'), 10) > 0) {
    setTimeout(function () {
      if (!document.querySelector('input:focus, select:focus, textarea:focus')) { window.location.reload(); }
    }, parseInt(rafraichir.getAttribute('data-rafraichir'), 10) * 1000);
  }

  // ---------- Identification d'un Mac : référence -> année -> couleurs / processeurs ----------
  document.querySelectorAll('[data-identification]').forEach(function (bloc) {
    var modeles = {};
    try { modeles = JSON.parse(bloc.querySelector('[data-modeles]').textContent); } catch (e) { return; }
    var champ = function (nom) { return bloc.querySelector('[data-champ="' + nom + '"]'); };
    var ref = champ('reference'), selModele = champ('modele'), selCouleur = champ('couleur'), selProc = champ('processeur');
    var ram = champ('ram'), ssd = champ('ssd');
    var aide = bloc.querySelector('[data-aide-modele]');
    function options(select, liste, vide, garder) {
      var avant = garder ? select.value : '';
      select.innerHTML = '';
      var o = document.createElement('option'); o.value = ''; o.textContent = vide; select.appendChild(o);
      liste.forEach(function (x) {
        var opt = document.createElement('option');
        opt.value = x.valeur; opt.textContent = x.texte;
        if (String(x.valeur) === String(avant)) { opt.selected = true; }
        select.appendChild(opt);
      });
    }
    function datalist(id, valeurs) {
      var d = document.getElementById(id);
      if (!d) { return; }
      d.innerHTML = valeurs.map(function (v) { return '<option value="' + v + '">'; }).join('');
    }
    function modeleChoisi() {
      var liste = modeles[(ref.value || '').trim().toUpperCase()] || [];
      var id = selModele.value;
      return liste.filter(function (m) { return String(m.id) === id; })[0] || (liste.length === 1 ? liste[0] : null);
    }
    function majDetails() {
      var liste = modeles[(ref.value || '').trim().toUpperCase()] || [];
      var m = modeleChoisi();
      var couleurs = m ? m.couleurs : liste.reduce(function (acc, x) {
        x.couleurs.forEach(function (c) { if (acc.indexOf(c) < 0) { acc.push(c); } }); return acc;
      }, []);
      options(selCouleur, couleurs.map(function (c) { return { valeur: c, texte: c }; }), 'Non précisée', true);
      options(selProc, (m ? m.processeurs : []).map(function (p) { return { valeur: p.id, texte: p.nom }; }),
        m && m.processeurs.length ? 'Non renseigné' : '—', true);
      datalist('liste-ram', m ? m.ram : []);
      datalist('liste-ssd', m ? m.ssd : []);
      if (ram) { ram.placeholder = m && m.ram.length ? m.ram.join(' / ') : 'inconnue'; }
      if (ssd) { ssd.placeholder = m && m.ssd.length ? m.ssd.join(' / ') : 'inconnu'; }
      if (aide) {
        var r = (ref.value || '').trim().toUpperCase();
        aide.innerHTML = '';
        if (r.length === 5 && !liste.length) {
          aide.innerHTML = '<span style="color:var(--danger)">Référence ' + r + ' inconnue de la base Apple.</span>';
        } else if (m) {
          aide.textContent = m.libelle + (m.ram_soudee ? ' · mémoire soudée' : '') + (m.ssd_soude ? ' · SSD soudé' : '');
        } else if (liste.length > 1) {
          aide.textContent = liste.length + ' années possibles : choisissez la bonne (voir « À propos de ce Mac » ou l\'étiquette).';
        }
      }
    }
    ref.addEventListener('input', function () {
      var liste = modeles[(ref.value || '').trim().toUpperCase()] || [];
      options(selModele, liste.map(function (m) { return { valeur: m.id, texte: m.libelle }; }), liste.length ? 'Choisir…' : '—', true);
      if (liste.length === 1) { selModele.value = String(liste[0].id); }
      majDetails();
    });
    selModele.addEventListener('change', majDetails);
  });

  // ---------- Diagnostic ----------
  var formDiag = document.getElementById('form-diagnostic');
  if (formDiag) {
    var resumeDiag = formDiag.querySelector('[data-resume-diag]');
    var majDiag = function () {
      var n = { ok: 0, defectueux: 0, absent: 0, non_teste: 0, test_impossible: 0 };
      formDiag.querySelectorAll('[data-point]').forEach(function (ligne) {
        var coche = ligne.querySelector('input[type=radio]:checked');
        var etat = coche ? coche.value : 'non_teste';
        n[etat] = (n[etat] || 0) + 1;
        ligne.classList.remove('ok', 'defectueux', 'absent', 'non_teste', 'test_impossible');
        ligne.classList.add(etat);
      });
      if (resumeDiag) {
        resumeDiag.innerHTML = '<strong>' + n.ok + '</strong> fonctionnels · <strong style="color:var(--danger)">' + n.defectueux +
          '</strong> défectueux · ' + n.non_teste + ' non testés' + (n.test_impossible ? ' · ' + n.test_impossible + ' test impossible' : '') +
          (n.absent ? ' · ' + n.absent + ' absents' : '');
      }
    };
    formDiag.addEventListener('change', majDiag);
    formDiag.querySelectorAll('[data-tout-etat]').forEach(function (b) {
      b.addEventListener('click', function () {
        var etat = b.getAttribute('data-tout-etat');
        formDiag.querySelectorAll('[data-point]').forEach(function (ligne) {
          var coche = ligne.querySelector('input[type=radio]:checked');
          if (etat === 'ok' && coche && coche.value !== 'non_teste') { return; } // ne touche pas aux points déjà notés
          var r = ligne.querySelector('input[type=radio][value="' + etat + '"]');
          if (r) { r.checked = true; }
        });
        majDiag();
      });
    });
    majDiag();
  }

  // Sections repliables : l'état ouvert/fermé de chacune est retenu d'une visite à l'autre.
  document.querySelectorAll('details[data-repli]').forEach(function (d) {
    var cle = 'repli:' + d.getAttribute('data-repli');
    try {
      var memo = window.localStorage.getItem(cle);
      if (memo === '1') { d.open = true; } else if (memo === '0') { d.open = false; }
    } catch (e) { /* stockage indisponible : on garde l'état par défaut */ }
    d.addEventListener('toggle', function () {
      try { window.localStorage.setItem(cle, d.open ? '1' : '0'); } catch (e) { /* rien */ }
    });
  });

  // Un lien vers une ancre (#rentabilite, #identification…) ouvre la section repliée qui la contient.
  function ouvrirAncre() {
    if (!window.location.hash) { return; }
    var cible = document.getElementById(window.location.hash.slice(1));
    if (!cible) { return; }
    for (var n = cible; n; n = n.parentElement) { if (n.tagName === 'DETAILS') { n.open = true; } }
    cible.scrollIntoView({ block: 'start' });
  }
  ouvrirAncre();
  window.addEventListener('hashchange', ouvrirAncre);

  // Menus « Plus » : un seul ouvert à la fois, fermés par un clic ailleurs ou Échap.
  var menusPlus = Array.prototype.slice.call(document.querySelectorAll('details.menu-plus'));
  menusPlus.forEach(function (m) {
    m.addEventListener('toggle', function () {
      if (m.open) { menusPlus.forEach(function (x) { if (x !== m) { x.open = false; } }); }
    });
  });
  document.addEventListener('click', function (e) {
    menusPlus.forEach(function (m) { if (m.open && !m.contains(e.target)) { m.open = false; } });
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { menusPlus.forEach(function (m) { m.open = false; }); }
  });

  // Bouton « tout imprimer » : coche toutes les cases du formulaire avant l'envoi.
  document.querySelectorAll('[data-cocher-tout-avant]').forEach(function (b) {
    b.addEventListener('click', function () {
      b.form.querySelectorAll('input[type=checkbox][name=codes]').forEach(function (c) { c.checked = true; });
    });
  });

  // « Autres pièces » repliées (démontage en série) : les champs restent envoyés avec le formulaire.
  document.querySelectorAll('[data-montrer-secondaires]').forEach(function (b) {
    b.addEventListener('click', function () {
      var cible = document.getElementById(b.getAttribute('data-montrer-secondaires'));
      if (!cible) { return; }
      var montre = cible.classList.toggle('reduit') === false;
      b.querySelector('span').textContent = montre ? 'Masquer les autres pièces'
        : 'Autres pièces (' + cible.querySelectorAll('.secondaire').length + ')';
    });
  });

  // ---------- Démontage : décisions, ensembles, origine ----------
  var formDem = document.querySelector('[data-demontage]');
  if (formDem) {
    // « Autres pièces » : celles jamais vendues seules, repliées d'office (toujours envoyées avec le formulaire).
    var boutonAutres = formDem.querySelector('[data-autres-pieces]');
    if (boutonAutres) {
      boutonAutres.addEventListener('click', function () {
        var arbre = formDem.querySelector('.arbre');
        var montre = arbre.classList.toggle('reduit') === false;
        boutonAutres.setAttribute('aria-pressed', montre ? 'true' : 'false');
        boutonAutres.querySelector('span').textContent = montre ? 'Masquer les autres pièces'
          : 'Autres pièces (' + arbre.querySelectorAll('.noeud.secondaire').length + ')';
      });
    }
    var noeuds = Array.prototype.slice.call(formDem.querySelectorAll('[data-noeud]'));
    // Récupération (récupérée, ensemble, non récupérable, absente) <-> décision enregistrée (vente, ensemble…)
    var VERS_DECISION = { recuperee: 'vente', ensemble: 'ensemble', non_recuperable: 'non_recupere', absente: 'absent' };
    var VERS_RECUP = { vente: 'recuperee', interne: 'recuperee', ensemble: 'ensemble', non_recupere: 'non_recuperable', absent: 'absente' };
    var decision = function (n) {
      var c = n.querySelector('input[type=radio]:checked');
      if (c) { return VERS_DECISION[c.value] || c.value; }
      return (n.querySelector('input[type=hidden][name^=decision_]') || {}).value;
    };
    var choisir = function (n, v) {
      var r = n.querySelector('input[type=radio][value="' + (VERS_RECUP[v] || v) + '"]');
      if (r) { r.checked = true; }
    };
    var majAxes = function (n) {
      // Grade esthétique inutile pour une pièce absente ou non récupérée ; « HS » si récupérée défectueuse.
      var d = decision(n);
      var grade = n.querySelector('[data-grade-esth]');
      var etat = n.querySelector('[data-etat-tech]');
      var hs = n.querySelector('[data-badge-hs]');
      var recuperee = ['vente', 'ensemble', 'interne'].indexOf(d) >= 0;
      if (grade) { grade.disabled = !recuperee; grade.style.opacity = recuperee ? '' : '.35'; }
      if (etat) { etat.disabled = d === 'absent'; etat.style.opacity = d === 'absent' ? '.35' : ''; }
      if (hs) { hs.hidden = !(recuperee && etat && etat.value === 'defectueux'); }
    };
    var resumeDem = formDem.querySelector('[data-resume-demontage]');
    var blocPreuve = document.querySelector('[data-bloc-preuve]');
    var majDem = function (source) {
      var parDecision = {};
      noeuds.forEach(function (n) { parDecision[n.getAttribute('data-code')] = decision(n); });
      noeuds.forEach(function (n) {
        var parent = n.getAttribute('data-parent');
        if (parent && source && source.getAttribute('data-code') === parent) {
          var dp = parDecision[parent];
          var d = decision(n);
          if (dp !== 'vente' && dp !== 'interne' && d === 'ensemble') {
            choisir(n, n.getAttribute('data-faible') === '1' ? 'non_recupere' : 'vente');
          } else if ((dp === 'vente' || dp === 'interne') && d === 'vente' && !n.classList.contains('defaut-diag')) {
            choisir(n, 'ensemble');
          }
          parDecision[n.getAttribute('data-code')] = decision(n);
        }
        var ens = n.querySelector('input[type=radio][value=ensemble]');
        if (ens) {
          var ok = parDecision[parent] === 'vente' || parDecision[parent] === 'interne';
          ens.disabled = !ok;
          ens.parentNode.style.opacity = ok ? '' : '.35';
        }
        var cree = ['vente', 'ensemble', 'interne'].indexOf(decision(n)) >= 0;
        n.classList.toggle('inactif', !cree);
        n.classList.toggle('dans-ensemble', decision(n) === 'ensemble');
        majAxes(n);
      });
      var vente = 0, ensemble = 0, interne = 0, apple = false;
      noeuds.forEach(function (n) {
        var d = decision(n);
        var q = parseInt((n.querySelector('input[name^=quantite_]') || {}).value || '1', 10) || 1;
        if (d === 'vente') { vente += q; } else if (d === 'ensemble') { ensemble += q; } else if (d === 'interne') { interne += q; }
        var o = n.querySelector('[data-origine]');
        if (o && o.value === 'apple' && ['vente', 'ensemble', 'interne'].indexOf(d) >= 0) { apple = true; }
      });
      if (resumeDem) {
        resumeDem.innerHTML = '<strong>' + (vente + interne) + '</strong> pièce(s) récupérée(s)' +
          (ensemble ? ' <span class="doux">· ' + ensemble + ' laissée(s) dans leur ensemble</span>' : '');
      }
      if (blocPreuve) {
        blocPreuve.classList.toggle('panneau-accent', apple);
        var champ = blocPreuve.querySelector('input[name=preuve_origine]');
        if (champ) {
          champ.required = apple;
          if (apple && !champ.value && blocPreuve.tagName === 'DETAILS') { blocPreuve.open = true; }
        }
      }
    };
    var origineGlobale = formDem.querySelector('[data-origine-globale]');
    if (origineGlobale) {
      origineGlobale.addEventListener('change', function () {
        formDem.querySelectorAll('[data-origine]').forEach(function (o) { o.value = origineGlobale.value; });
      });
    }
    formDem.addEventListener('change', function (e) {
      var n = e.target.closest('[data-noeud]');
      if (e.target.matches('[data-dommage]')) {
        var note = n.querySelector('.note-defaut');
        if (note) { note.hidden = !e.target.checked; if (e.target.checked) { note.focus(); } }
      }
      majDem(e.target.type === 'radio' ? n : null);
    });
    majDem(null);
  }


  // ---------- Fenêtre de confirmation (remplace la boîte grise de Windows) ----------
  // <form data-confirmer="Question ?" data-confirmer-bouton="Supprimer" [data-confirmer-detail="…"]>
  // ou sur un bouton : <button data-confirmer="…">. Échap ou « Annuler » ferme sans rien faire.
  var dialogue = null;
  function fenetreConfirmation(question, bouton, detail, danger) {
    return new Promise(function (resoudre) {
      if (!dialogue) {
        dialogue = document.createElement('div');
        dialogue.className = 'voile-confirmation';
        dialogue.innerHTML = '<div class="confirmation" role="alertdialog" aria-modal="true" aria-labelledby="confirmation-question">' +
          '<p class="confirmation-question" id="confirmation-question"></p><p class="confirmation-detail"></p>' +
          '<div class="confirmation-actions"><button type="button" class="discret" data-non>Annuler</button>' +
          '<button type="button" data-oui></button></div></div>';
        document.body.appendChild(dialogue);
      }
      dialogue.querySelector('.confirmation-question').textContent = question;
      var d = dialogue.querySelector('.confirmation-detail');
      d.textContent = detail || ''; d.hidden = !detail;
      var oui = dialogue.querySelector('[data-oui]'), non = dialogue.querySelector('[data-non]');
      oui.textContent = bouton || 'Confirmer';
      oui.className = danger ? 'danger' : 'primaire';
      var avantFocus = document.activeElement;
      dialogue.classList.add('ouvert');
      setTimeout(function () { (danger ? non : oui).focus(); }, 30);
      var fermer = function (r) {
        dialogue.classList.remove('ouvert');
        oui.onclick = non.onclick = dialogue.onclick = null;
        document.removeEventListener('keydown', clavier, true);
        if (avantFocus && avantFocus.focus) { avantFocus.focus(); }
        resoudre(r);
      };
      var clavier = function (e) {
        if (e.key === 'Escape') { e.preventDefault(); fermer(false); }
        if (e.key === 'Tab') { // le focus reste dans la fenêtre
          e.preventDefault(); (document.activeElement === oui ? non : oui).focus();
        }
      };
      document.addEventListener('keydown', clavier, true);
      oui.onclick = function () { fermer(true); };
      non.onclick = function () { fermer(false); };
      dialogue.onclick = function (e) { if (e.target === dialogue) { fermer(false); } };
    });
  }
  window.StockConfirmer = fenetreConfirmation;


  // ---------- Tri des tableaux : <table data-triable> — clic sur un en-tête ----------
  function valeurTri(cellule) {
    if (!cellule) { return ''; }
    var brut = (cellule.getAttribute('data-tri') || cellule.innerText || '').trim();
    var date = brut.match(/^(\d{2})\/(\d{2})\/(\d{4})/);
    if (date) { return Number(date[3] + date[2] + date[1]); }
    var n = brut.replace(/[\s\u00a0\u202f]/g, '').replace(/[€%]|Go$|pièces?$/g, '').replace(',', '.');
    if (/^[-+−]?\d+(\.\d+)?$/.test(n)) { return Number(n.replace('−', '-')); }
    return brut.toLowerCase();
  }
  document.querySelectorAll('table[data-triable]').forEach(function (table) {
    var corps = table.tBodies[0];
    if (!corps) { return; }
    table.querySelectorAll('thead th').forEach(function (th, index) {
      if (th.classList.contains('case') || !th.textContent.trim()) { return; }
      th.classList.add('triable');
      th.tabIndex = 0;
      th.title = 'Trier';
      var trier = function () {
        var lignes = Array.prototype.filter.call(corps.rows, function (tr) { return tr.cells.length > 1; });
        if (lignes.length < 2) { return; }
        var sens = th.getAttribute('aria-sort') === 'ascending' ? -1 : 1;
        table.querySelectorAll('thead th').forEach(function (autre) { autre.removeAttribute('aria-sort'); });
        th.setAttribute('aria-sort', sens === 1 ? 'ascending' : 'descending');
        lignes.sort(function (a, b) {
          var x = valeurTri(a.cells[index]), y = valeurTri(b.cells[index]);
          if (x === '' && y !== '') { return 1; }
          if (y === '' && x !== '') { return -1; }
          if (typeof x === 'number' && typeof y === 'number') { return (x - y) * sens; }
          return String(x).localeCompare(String(y), 'fr', { numeric: true }) * sens;
        });
        lignes.forEach(function (tr) { corps.appendChild(tr); });
        // Trié par une colonne : les intertitres de groupe (référence — couleur) n'ont plus de sens.
        Array.prototype.forEach.call(corps.rows, function (tr) { if (tr.cells.length <= 1) { tr.hidden = true; } });
      };
      th.addEventListener('click', function (e) { if (!e.target.closest('input, a, button')) { trier(); } });
      th.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); trier(); } });
    });
  });

  // ---------- Actions rapides (Ctrl+K), raccourcis « g » + lettre, aide « ? » ----------
  var donneesActions = document.getElementById('actions-rapides');
  var ACTIONS = (donneesActions ? JSON.parse(donneesActions.textContent) : []).map(function (a) {
    return { t: a[0], u: a[1], g: a[2], k: a[3], r: a[4] };
  });
  var palette = null, choix = 0, resultats = [];
  function sansAccents(t) { return (t || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, ''); }
  function filtrerActions(q) {
    var mots = sansAccents(q).split(/\s+/).filter(Boolean);
    var liste = ACTIONS.filter(function (a) {
      var t = sansAccents(a.t + ' ' + (a.k || '') + ' ' + a.g);
      return mots.every(function (m) { return t.indexOf(m) >= 0; });
    });
    if (q.trim()) {
      if (/^[a-z]{1,4}-?\d{2,}/i.test(q.trim()) || /^[a-z0-9]{8,14}$/i.test(q.trim())) {
        liste.unshift({ t: 'Ouvrir « ' + q.trim().toUpperCase() + ' »', u: donneesActions.getAttribute('data-aller') + '?code=' + encodeURIComponent(q.trim()), g: 'Code scanné ou saisi' });
      }
      liste.push({ t: 'Chercher « ' + q.trim() + ' » partout', u: donneesActions.getAttribute('data-recherche') + '?q=' + encodeURIComponent(q.trim()), g: 'Recherche' });
    }
    return liste.slice(0, 12);
  }
  function dessinerPalette() {
    var ul = palette.querySelector('ul');
    ul.innerHTML = '';
    resultats.forEach(function (a, i) {
      var li = document.createElement('li');
      li.className = i === choix ? 'actif' : '';
      li.setAttribute('role', 'option');
      li.setAttribute('aria-selected', i === choix ? 'true' : 'false');
      var titre = document.createElement('span'); titre.textContent = a.t;
      var groupe = document.createElement('small'); groupe.textContent = a.g;
      li.appendChild(titre); li.appendChild(groupe);
      if (a.r) { var kbd = document.createElement('kbd'); kbd.textContent = a.r; li.appendChild(kbd); }
      li.addEventListener('mousemove', function () { if (choix !== i) { choix = i; dessinerPalette(); } });
      li.addEventListener('click', function () { allerA(a); });
      ul.appendChild(li);
    });
    if (!resultats.length) {
      var vide = document.createElement('li'); vide.className = 'aucun'; vide.textContent = 'Aucune action. Entrée cherche partout.'; ul.appendChild(vide);
    }
    var actif = ul.querySelector('.actif');
    if (actif && actif.scrollIntoView) { actif.scrollIntoView({ block: 'nearest' }); }
  }
  function allerA(a) { if (a && a.u) { fermerPalette(); window.location.href = a.u; } }
  var focusAvantPalette = null;
  function fermerPalette() {
    if (!palette || !palette.classList.contains('ouvert')) { return; }
    palette.classList.remove('ouvert');
    var champ = palette.querySelector('input');
    if (document.activeElement === champ) { champ.blur(); }
    if (focusAvantPalette && focusAvantPalette.focus && focusAvantPalette !== document.body) { focusAvantPalette.focus(); }
  }
  function ouvrirPalette(aide) {
    if (!palette) {
      palette = document.createElement('div');
      palette.className = 'voile-confirmation voile-palette';
      palette.innerHTML = '<div class="palette" role="dialog" aria-modal="true" aria-label="Actions rapides">' +
        '<div class="palette-saisie"><input type="search" placeholder="Aller à une page, une action, ou taper un code (P-000245, MAC-012…)" aria-label="Action rapide" autocomplete="off"></div>' +
        '<ul role="listbox"></ul><div class="palette-aide"></div></div>';
      document.body.appendChild(palette);
      var champ = palette.querySelector('input');
      champ.addEventListener('input', function () { choix = 0; resultats = filtrerActions(champ.value); dessinerPalette(); });
      champ.addEventListener('keydown', function (e) {
        if (e.key === 'ArrowDown') { e.preventDefault(); choix = Math.min(choix + 1, resultats.length - 1); dessinerPalette(); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); choix = Math.max(choix - 1, 0); dessinerPalette(); }
        else if (e.key === 'Enter') { e.preventDefault(); allerA(resultats[choix]); }
        else if (e.key === 'Escape') { e.preventDefault(); fermerPalette(); }
      });
      palette.addEventListener('click', function (e) { if (e.target === palette) { fermerPalette(); } });
      var raccourcis = ACTIONS.filter(function (a) { return a.r; }).map(function (a) {
        return '<span><kbd>' + a.r + '</kbd> ' + a.t + '</span>';
      }).join('');
      palette.querySelector('.palette-aide').innerHTML = '<strong>Raccourcis</strong><div class="palette-raccourcis">' +
        '<span><kbd>Ctrl K</kbd> actions rapides</span><span><kbd>/</kbd> scanner ou chercher</span><span><kbd>?</kbd> cette aide</span>' +
        '<span><kbd>Échap</kbd> fermer</span>' + raccourcis + '</div>';
    }
    var champ2 = palette.querySelector('input');
    if (!palette.classList.contains('ouvert')) { focusAvantPalette = document.activeElement; }
    champ2.value = ''; choix = 0; resultats = filtrerActions(''); dessinerPalette();
    palette.classList.toggle('avec-aide', !!aide);
    palette.classList.add('ouvert');
    champ2.focus(); // tout de suite : une saisie ou un scan rapide ne doit pas partir dans la page
    setTimeout(function () { if (document.activeElement !== champ2) { champ2.focus(); } }, 30);
  }
  window.StockActions = ouvrirPalette;
  document.querySelectorAll('[data-palette]').forEach(function (b) {
    b.addEventListener('click', function (e) { e.preventDefault(); ouvrirPalette(false); });
  });
  var attenteG = 0;
  document.addEventListener('keydown', function (e) {
    if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); ouvrirPalette(false); return; }
    var cible = e.target;
    if (cible && (/^(INPUT|TEXTAREA|SELECT)$/.test(cible.tagName) || cible.isContentEditable)) { return; }
    if (e.ctrlKey || e.altKey || e.metaKey) { return; }
    if (document.querySelector('.voile-confirmation.ouvert')) { return; }
    if (e.key === '?') { e.preventDefault(); ouvrirPalette(true); return; }
    if (e.key === 'g') { attenteG = Date.now(); return; }
    // (un lecteur de codes-barres tape en moins de 50 ms : jamais pris pour un raccourci)
    if (attenteG && Date.now() - attenteG > 50 && Date.now() - attenteG < 1200 && e.key.length === 1) {
      attenteG = 0;
      var a = ACTIONS.filter(function (x) { return x.r === 'g ' + e.key.toLowerCase(); })[0];
      if (a) { e.preventDefault(); window.location.href = a.u; }
    }
  });
  var motsDanger = /supprim|retir|abandon|sortir|restaur|effac|annul|vider|détach/i;
  function demander(el, suite) {
    var q = el.getAttribute('data-confirmer');
    var b = el.getAttribute('data-confirmer-bouton');
    var danger = el.hasAttribute('data-confirmer-danger') || motsDanger.test(b || q);
    fenetreConfirmation(q, b, el.getAttribute('data-confirmer-detail'), danger).then(function (ok) { if (ok) { suite(); } });
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button[data-confirmer], input[type=submit][data-confirmer], a[data-confirmer]');
    if (!b || b.dataset.confirme === '1') { return; }
    e.preventDefault();
    demander(b, function () {
      if (b.tagName === 'A') { window.location.href = b.href; return; }
      b.dataset.confirme = '1';
      b.click();
      setTimeout(function () { delete b.dataset.confirme; }, 0);
    });
  }, true);
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!f.matches('form[data-confirmer]') || f.dataset.confirme === '1') { return; }
    e.preventDefault();
    var envoyeur = e.submitter;
    demander(f, function () {
      f.dataset.confirme = '1';
      if (envoyeur && envoyeur.name) { // garde le bouton qui a été cliqué (name/value)
        var h = document.createElement('input'); h.type = 'hidden'; h.name = envoyeur.name; h.value = envoyeur.value; f.appendChild(h);
      }
      HTMLFormElement.prototype.submit.call(f);
    });
  }, true);

  // ---------- Bouton occupé : pendant l'envoi, le bouton affiche ce qui se passe et ne peut pas être recliqué ----------
  document.addEventListener('submit', function (e) {
    if (e.defaultPrevented) { return; }
    var f = e.target;
    var b = e.submitter && e.submitter.hasAttribute('data-occupe') ? e.submitter : null;
    if (!b && !e.submitter) { b = f.querySelector('button[data-occupe]:not([type=button])'); } // validation par Entrée
    if (!b || f.target === '_blank') { return; }
    var texte = b.getAttribute('data-occupe');
    setTimeout(function () { // après l'envoi (sinon le bouton désactivé ne serait pas transmis)
      b.disabled = true;
      b.classList.add('en-cours');
      if (texte) { b.setAttribute('data-texte-avant', b.innerHTML); b.innerHTML = '<span class="roue" aria-hidden="true"></span>' + texte; }
    }, 0);
  });
  // Retour arrière du navigateur : on rend les boutons.
  window.addEventListener('pageshow', function () {
    document.querySelectorAll('button.en-cours').forEach(function (b) {
      b.disabled = false; b.classList.remove('en-cours');
      if (b.hasAttribute('data-texte-avant')) { b.innerHTML = b.getAttribute('data-texte-avant'); }
    });
  });

  // ---------- Messages en haut de page : les succès disparaissent seuls, les erreurs restent ----------
  document.querySelectorAll('.messages .message').forEach(function (m) {
    var x = document.createElement('button');
    x.type = 'button'; x.className = 'fermer-message'; x.setAttribute('aria-label', 'Fermer'); x.textContent = '×';
    x.addEventListener('click', function () { m.remove(); });
    m.appendChild(x);
    if (/\b(ok|info)\b/.test(m.className)) { // durée selon la longueur du texte ; la souris dessus la retient
      var survol = false;
      m.addEventListener('mouseenter', function () { survol = true; });
      m.addEventListener('mouseleave', function () { survol = false; });
      var attendre = function () {
        if (survol) { setTimeout(attendre, 1500); return; }
        m.classList.add('disparait'); setTimeout(function () { m.remove(); }, 400);
      };
      setTimeout(attendre, Math.min(15000, 6000 + m.textContent.length * 50));
    }
  });

  // ---------- Filtre instantané d'un tableau : <input data-filtre-tableau="#id-du-tableau"> ----------
  document.querySelectorAll('[data-filtre-tableau]').forEach(function (champ) {
    var tableau = document.querySelector(champ.getAttribute('data-filtre-tableau'));
    if (!tableau) { return; }
    var compte = document.querySelector('[data-compte-filtre="' + champ.getAttribute('data-filtre-tableau') + '"]');
    var appliquer = function () {
      var mots = champ.value.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').split(/\s+/).filter(Boolean);
      var vus = 0;
      tableau.querySelectorAll('tbody tr').forEach(function (tr) {
        var t = (tr.textContent + ' ' + (tr.getAttribute('data-recherche') || '')).toLowerCase()
          .normalize('NFD').replace(/[̀-ͯ]/g, '');
        var ok = mots.every(function (m) { return t.indexOf(m) >= 0; });
        tr.hidden = !ok; if (ok) { vus++; }
      });
      if (compte) { compte.textContent = vus; }
    };
    champ.addEventListener('input', appliquer);
    champ.addEventListener('keydown', function (e) { if (e.key === 'Escape') { champ.value = ''; appliquer(); } });
  });


  // ---------- Écran de contrôle : les chiffres se recalculent à chaque changement ----------
  // <form data-auto-actualiser> : un choix modifié renvoie le formulaire avec action=actualiser (rien n'est écrit),
  // et la page revient à la même hauteur. Les champs marqués data-sans-auto ne déclenchent rien.
  var cleDefilement = 'defilement:' + window.location.pathname;
  try {
    var hauteur = sessionStorage.getItem(cleDefilement);
    if (hauteur !== null) { sessionStorage.removeItem(cleDefilement); window.scrollTo(0, parseInt(hauteur, 10) || 0); }
  } catch (e) { /* stockage indisponible */ }
  document.querySelectorAll('form[data-auto-actualiser]').forEach(function (form) {
    var garderHauteur = function () { try { sessionStorage.setItem(cleDefilement, String(window.scrollY)); } catch (e) { /* rien */ } };
    form.addEventListener('submit', garderHauteur);
    var minuterie = null;
    form.addEventListener('change', function (e) {
      var champ = e.target;
      if (!champ.matches('select, input[type=checkbox], input[type=radio]') || champ.closest('[data-sans-auto]') ||
          champ.hasAttribute('data-sans-auto') || /^groupe_/.test(champ.name || '')) { return; }
      clearTimeout(minuterie);
      minuterie = setTimeout(function () { // plusieurs cases cochées d'affilée : un seul envoi
        var h = document.createElement('input'); h.type = 'hidden'; h.name = 'action'; h.value = 'actualiser';
        form.appendChild(h);
        garderHauteur();
        form.classList.add('actualisation');
        HTMLFormElement.prototype.submit.call(form);
      }, 450);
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
      var texte = etiquette.querySelector('span:not([data-compte-photos])') || etiquette.querySelector('span');
      var sansRechargement = zone.hasAttribute('data-sans-rechargement');
      window.StockPhotos.envoyer(zone.getAttribute('data-url'), champ.files, function (i, n) {
        if (texte) { texte.textContent = i + '/' + n + '…'; }
      }).then(function (r) {
        if (!r.ok || r.captures) { alert(r.message || 'Envoi impossible.'); }
        if (!sansRechargement) { window.location.reload(); return; }
        // Diagnostic : on reste sur la page pour ne pas perdre les choix en cours.
        etiquette.classList.remove('envoi');
        var compte = zone.querySelector('[data-compte-photos]');
        if (compte && r.ok) { compte.textContent = (parseInt(compte.textContent || '0', 10) || 0) + champ.files.length; }
        champ.value = '';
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
        if (synchroEnCours && d.synchro && !d.synchro.en_cours) {
          synchroEnCours = false;
          // Synchro eBay finie : jamais de rechargement surprise pendant le travail, un bouton discret à la place.
          if (!document.querySelector('[data-synchro-finie]')) {
            var b = document.createElement('button');
            b.type = 'button'; b.className = 'toast-actualiser'; b.setAttribute('data-synchro-finie', '');
            b.textContent = 'Synchronisation eBay terminée — Actualiser';
            b.addEventListener('click', function () { window.location.reload(); });
            document.body.appendChild(b);
          }
        }
      }).catch(function () { /* logiciel arrêté : on garde l'affichage */ });
    };
    setInterval(maj, synchroEnCours ? 2500 : 10000);
    setTimeout(maj, 1500);
  }
  // Mise à jour du logiciel : avancement du téléchargement, puis attente du redémarrage.
  var pageMaj = document.querySelector('[data-maj-en-cours]');
  if (pageMaj) {
    var barreMaj = pageMaj.querySelector('[data-maj-barre]');
    var etapeMaj = pageMaj.querySelector('[data-maj-etape]');
    var suivreMaj = function () {
      fetch('/api/mise-a-jour', { cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (d) {
        var i = d.installation || {};
        if (i.erreur || !i.etape) { window.location.reload(); return; }
        if (etapeMaj) { etapeMaj.innerHTML = '<strong></strong>'; etapeMaj.firstChild.textContent = i.etape; }
        if (barreMaj && i.total) { barreMaj.style.width = Math.min(100, Math.round(100 * i.fait / i.total)) + '%'; }
        setTimeout(suivreMaj, 1000);
      }).catch(function () {
        // Le logiciel s'est fermé pour s'installer : on attend qu'il réponde à nouveau.
        if (etapeMaj) { etapeMaj.innerHTML = '<strong>Redémarrage sur la nouvelle version…</strong>'; }
        setTimeout(function attendre() {
          fetch('/api/logiciel', { cache: 'no-store' }).then(function () { window.location.href = '/'; })
            .catch(function () { setTimeout(attendre, 2000); });
        }, 3000);
      });
    };
    setTimeout(suivreMaj, 800);
  }
})();

// ---------- Rangement : scan de la pièce / du produit, puis du bac ; enregistrement seulement si les deux sont valides ----------
(function () {
  var form = document.querySelector('[data-rangement]');
  if (!form) { return; }
  var champs = { article: form.querySelector('[data-scan="article"]'), bac: form.querySelector('[data-scan="bac"]') };
  var valide = { article: false, bac: false };
  var bouton = form.querySelector('[data-enregistrer]');
  var prise = form.querySelector('[data-prise]');
  var cible = null;

  function statut(role, ok, texte) {
    var el = form.querySelector('[data-statut="' + role + '"]');
    el.className = 'statut-scan' + (ok === true ? ' ok' : ok === false ? ' erreur' : '');
    el.textContent = texte || '';
  }
  function maj() { bouton.disabled = !(valide.article && valide.bac); }
  function invalider(role) {
    valide[role] = false;
    if (role === 'article') { valide.bac = false; }
    maj();
  }
  function verifier(role) {
    var valeur = champs[role].value.trim();
    invalider(role);
    if (!valeur) { statut(role, null, ''); return; }
    if (role === 'bac' && !valide.article) {
      statut('bac', false, champs.article.value.trim() ? "Attendez la vérification de la pièce." : "Scannez d'abord la pièce ou le produit.");
      if (!champs.article.value.trim()) { champs.article.focus(); }
      return;
    }
    var corps = { article: champs.article.value.trim() };
    if (role === 'bac') { corps.bac = valeur; }
    statut(role, null, 'Vérification…');
    fetch(form.getAttribute('data-api'), {
      method: 'POST', credentials: 'same-origin', body: JSON.stringify(corps),
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' }
    }).then(function (r) { return r.json(); })
      .catch(function () { return { ok: false, message: 'Logiciel injoignable : réessayez.' }; })
      .then(function (r) {
        if (champs[role].value.trim() !== valeur) { return; }      // le champ a changé entre-temps
        if (role === 'bac' && corps.article !== champs.article.value.trim()) { return; }
        valide[role] = !!r.ok;
        if (r.ok && r.code) { champs[role].value = r.code; }
        statut(role, !!r.ok, r.message || (r.ok ? '' : 'Scan non valable.'));
        maj();
        if (!r.ok) { champs[role].select(); return; }
        if (role === 'article') {
          if (champs.bac.value.trim()) { verifier('bac'); } else { champs.bac.focus(); }
        } else {
          bouton.focus();                                           // « Entrée » enregistre
        }
      });
  }

  ['article', 'bac'].forEach(function (role) {
    var champ = champs[role];
    champ.addEventListener('input', function () { invalider(role); statut(role, null, ''); });
    champ.addEventListener('change', function () { verifier(role); });
    champ.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter') { return; }
      e.preventDefault();                                           // le Zebra finit par « Entrée » : on vérifie, on n'envoie pas
      verifier(role);
    });
  });
  form.addEventListener('submit', function (e) {
    if (!(valide.article && valide.bac)) {
      e.preventDefault();
      if (!valide.article) { statut('article', false, champs.article.value.trim() ? 'Pièce ou produit non valable.' : "Scannez d'abord la pièce ou le produit."); }
      else { statut('bac', false, champs.bac.value.trim() ? 'Bac non valable.' : 'Scannez le bac de destination.'); }
    }
  });

  // Téléphone : photo de l'étiquette -> code lu -> même vérification.
  form.querySelectorAll('[data-photo]').forEach(function (b) {
    b.addEventListener('click', function () { cible = b.getAttribute('data-photo'); prise.value = ''; prise.click(); });
  });
  prise.addEventListener('change', function () {
    var fichier = prise.files && prise.files[0];
    if (!fichier || !cible) { return; }
    var role = cible;
    statut(role, null, 'Lecture du code…');
    var reduction = window.StockPhotos ? window.StockPhotos.reduire(fichier, 2000) : Promise.resolve(fichier);
    reduction.then(function (image) {
      var donnees = new FormData();
      donnees.append('photo', image, 'scan.jpg');
      return fetch(form.getAttribute('data-api-photo'), { method: 'POST', body: donnees, credentials: 'same-origin',
        headers: { 'Accept': 'application/json' } }).then(function (r) { return r.json(); });
    }).catch(function () { return { ok: false, message: 'Logiciel injoignable.' }; }).then(function (r) {
      if (!r.ok) { statut(role, false, r.message || 'Aucun code lu.'); return; }
      var prefixe = role === 'bac' ? /^BAC-/i : /^(P|PR)-/i;
      var code = r.codes.filter(function (c) { return prefixe.test(c); })[0] || r.codes[0];
      champs[role].value = code;
      verifier(role);
    });
  });

  if (champs.article.value.trim()) { verifier('article'); }
})();

// ---------- « Supprimer la sélection » : visible dès qu'une case est cochée (palettes, bacs) ----------
document.addEventListener('change', function (e) {
  var form = e.target.closest && e.target.closest('form');
  var bouton = form && form.querySelector('[data-selection-bouton]');
  if (!bouton) { return; }
  var n = form.querySelectorAll('tbody input[type=checkbox]:checked').length;
  bouton.hidden = !n;
  bouton.lastChild.textContent = n ? 'Supprimer la sélection (' + n + ')' : 'Supprimer la sélection';
});

// ---------- Lignes cliquables (résultats de recherche d'un MacBook) : toute la ligne ouvre la fiche ----------
document.addEventListener('click', function (e) {
  var ligne = e.target.closest && e.target.closest('tr.ligne-cliquable[data-lien]');
  if (!ligne || e.target.closest('a, button, input, select, label, textarea, td.case, details')) { return; }
  if (window.getSelection && String(window.getSelection()).length) { return; }  // texte sélectionné : on ne quitte pas la page
  window.location.href = ligne.getAttribute('data-lien');
});

/* Photos ajoutées sur place (atelier d'annonces, page d'annonce) : envoyées au produit sans quitter la page. */
(function () {
  'use strict';
  document.addEventListener('change', function (ev) {
    var champ = ev.target;
    if (!champ.matches || !champ.matches('[data-ajout-photos]')) { return; }
    var zone = champ.closest('[data-photos-produit]');
    if (!zone || !champ.files.length || !window.StockPhotos) { return; }
    var fichiers = Array.prototype.slice.call(champ.files);
    var etat = zone.querySelector('[data-etat-photos]');
    var bande = zone.querySelector('.bande-photos');
    zone.classList.add('envoi');
    window.StockPhotos.envoyer(zone.getAttribute('data-photos-produit'), fichiers, function (i, n) {
      if (etat) { etat.textContent = 'Envoi ' + i + '/' + n + '…'; }
    }).then(function (r) {
      zone.classList.remove('envoi');
      champ.value = '';
      if (etat) { etat.textContent = r.message || (r.ok ? 'Photos ajoutées.' : 'Échec de l\u2019envoi.'); }
      if (!r.ok || !bande) { return; }
      var vide = bande.querySelector('.vide');
      if (vide) { vide.remove(); }
      (r.photos || []).forEach(function (ph) {
        var bloc = document.createElement('span');
        bloc.className = 'photo-mini';
        var img = document.createElement('img');
        img.className = 'vignette';
        img.alt = '';
        img.src = ph.url;
        var x = document.createElement('button');
        x.type = 'button';
        x.className = 'retirer-photo';
        x.title = 'Retirer cette photo';
        x.textContent = '×';
        x.setAttribute('data-retirer-photo', ph.supprimer);
        bloc.appendChild(img);
        bloc.appendChild(x);
        bande.appendChild(bloc);
      });
      var ligne = zone.closest('tr');
      if (ligne) {
        ligne.querySelectorAll('.badge.danger').forEach(function (b) {
          if (/sans photo/.test(b.textContent)) { b.remove(); }
        });
      }
    });
  });
})();

/* Retirer une photo sans quitter la page (× sur la vignette). */
document.addEventListener('click', function (ev) {
  var bouton = ev.target.closest && ev.target.closest('[data-retirer-photo]');
  if (!bouton) { return; }
  ev.preventDefault();
  bouton.disabled = true;
  fetch(bouton.getAttribute('data-retirer-photo'), {
    method: 'POST', credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch', 'Accept': 'application/json' }
  }).then(function (r) { return r.json(); }).then(function (r) {
    if (!r.ok) { bouton.disabled = false; return; }
    var bloc = bouton.closest('.photo-mini, .photo');
    if (bloc) { bloc.remove(); }
  }).catch(function () { bouton.disabled = false; });
});

/* Recherche pendant la frappe : <input data-recherche-auto="#zone"> met à jour la zone sans Entrée. */
(function () {
  document.querySelectorAll('[data-recherche-auto]').forEach(function (champ) {
    var form = champ.form, cible = champ.getAttribute('data-recherche-auto'), minuterie = null, derniere = 0;
    if (!form) return;
    champ.addEventListener('input', function () {
      clearTimeout(minuterie);
      minuterie = setTimeout(function () {
        var params = new URLSearchParams(new FormData(form));
        var url = (form.getAttribute('action') || location.pathname) + '?' + params.toString();
        var n = ++derniere;
        fetch(url, { headers: { 'X-Requested-With': 'fetch' } }).then(function (r) { return r.text(); }).then(function (html) {
          if (n !== derniere) return;   // une frappe plus récente est partie
          var doc = new DOMParser().parseFromString(html, 'text/html');
          var neuf = doc.querySelector(cible), ancien = document.querySelector(cible);
          if (neuf && ancien) { ancien.replaceWith(neuf); }
          history.replaceState(null, '', url);
        }).catch(function () {});
      }, 250);
    });
  });
})();

/* Diagnostic : le grade de la fiche et le grade de fin de diagnostic restent identiques. */
document.addEventListener('change', function (e) {
  var f = e.target.form;
  if (!f || f.id !== 'form-diagnostic') return;
  if (e.target.name === 'grade') {
    f.querySelectorAll('input[name=grade_final]').forEach(function (r) { r.checked = r.value === e.target.value; });
  } else if (e.target.name === 'grade_final' && f.elements.grade) {
    f.elements.grade.value = e.target.value;
  }
});

/* Photo à l'envers : ↻ tourne d'un quart de tour sans recharger la page (les choix en cours restent). */
document.addEventListener('click', function (e) {
  var bouton = e.target.closest && e.target.closest('[data-tourner-photo]');
  if (!bouton) return;
  e.preventDefault();
  e.stopPropagation();
  bouton.disabled = true;
  fetch(bouton.getAttribute('data-tourner-photo'), { method: 'POST', headers: { 'X-Requested-With': 'fetch' } }).then(function (r) {
    if (!r.ok) throw new Error();
    var t = '&t=' + Date.now();
    var photo = bouton.closest('.photo') || bouton.parentNode;
    photo.querySelectorAll('img').forEach(function (img) { img.src = img.src.replace(/&t=\d+/, '') + t; });
    photo.querySelectorAll('a[href*="/photos/"]').forEach(function (a) { a.href = a.href.replace(/&t=\d+/, '') + t; });
  }).catch(function () { alert("Impossible de tourner cette photo."); }).finally(function () { bouton.disabled = false; });
}, true);

/* Fiche d'une pièce : flèches ← → pour passer à la précédente / suivante (hors champ de saisie). */
document.addEventListener('keydown', function (e) {
  if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
  var t = e.target;
  if (t && (t.isContentEditable || /INPUT|TEXTAREA|SELECT/.test(t.tagName))) return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  var lien = document.querySelector(e.key === 'ArrowLeft' ? '[data-nav-precedente]' : '[data-nav-suivante]');
  if (lien) { e.preventDefault(); location.href = lien.href; }
});

// Atelier d'annonces : un prix, un titre ou un SKU tapé est enregistré tout seul (plus besoin de « Enregistrer »).
(function () {
  const form = document.getElementById("atelier-annonces");
  if (!form) return;
  let minuterie = null;
  function enregistrer(champ) {
    const donnees = new FormData(form);
    donnees.set("action", "enregistrer");
    const etat = champ.closest("label") || champ.parentNode;
    fetch(form.action, { method: "POST", body: donnees, headers: { "X-Requested-With": "fetch" } })
      .then((r) => { if (!r.ok) throw new Error(); marque(etat, "✔ enregistré", "ok"); })
      .catch(() => marque(etat, "non enregistré : cliquez « Enregistrer »", "danger"));
  }
  function marque(lieu, texte, genre) {
    let m = lieu.querySelector(".auto-enregistre");
    if (!m) { m = document.createElement("span"); m.className = "auto-enregistre petit"; lieu.appendChild(m); }
    m.textContent = " " + texte; m.style.color = genre === "ok" ? "var(--succes, #1a7f37)" : "var(--danger, #c62828)";
  }
  form.addEventListener("input", function (e) {
    const c = e.target;
    if (!c.name || !/^(prix|titre|sku)_/.test(c.name)) return;
    const ligne = c.closest("tr");
    if (ligne && c.name.startsWith("prix_")) {
      const badge = ligne.querySelector('[data-probleme="prix"]');
      if (badge) badge.style.display = c.value.trim() ? "none" : "";
    }
    clearTimeout(minuterie);
    minuterie = setTimeout(() => enregistrer(c), 800);
  });
})();

