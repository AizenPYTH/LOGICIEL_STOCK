/* Outils communs aux pages du PC. */
(function () {
  'use strict';

  // Case « tout cocher » des tableaux (data-tout-cocher="nom des cases", « codes » par défaut).
  document.querySelectorAll('[data-tout-cocher]').forEach(function (maitre) {
    maitre.addEventListener('change', function () {
      var form = maitre.closest('form');
      var nom = maitre.getAttribute('data-tout-cocher') || 'codes';
      form.querySelectorAll('input[type=checkbox][name="' + nom + '"]').forEach(function (c) {
        if (!c.disabled) { c.checked = maitre.checked; }
      });
    });
  });

  // Revue eBay : compteur de caractères de chaque titre.
  document.querySelectorAll('.revue-titre .champ-titre').forEach(function (champ) {
    var compte = champ.parentNode.querySelector('.compte-titre');
    champ.addEventListener('input', function () {
      compte.textContent = champ.value.length;
      compte.style.color = champ.value.length > 80 ? 'var(--danger)' : '';
    });
  });

  // Nom des fichiers choisis dans une zone de dépôt.
  document.querySelectorAll('input[type=file][data-nom-fichiers]').forEach(function (champ) {
    champ.addEventListener('change', function () {
      var zone = champ.closest('.depot');
      var texte = zone && zone.querySelector('small');
      if (texte && champ.files.length) {
        texte.textContent = Array.prototype.map.call(champ.files, function (f) { return f.name; }).join(', ');
        zone.classList.add('survol');
      }
    });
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
      var n = { ok: 0, defectueux: 0, absent: 0, non_teste: 0 };
      formDiag.querySelectorAll('[data-point]').forEach(function (ligne) {
        var coche = ligne.querySelector('input[type=radio]:checked');
        var etat = coche ? coche.value : 'non_teste';
        n[etat] = (n[etat] || 0) + 1;
        ligne.classList.remove('ok', 'defectueux', 'absent', 'non_teste');
        ligne.classList.add(etat);
      });
      if (resumeDiag) {
        resumeDiag.innerHTML = '<strong>' + n.ok + '</strong> fonctionnels · <strong style="color:var(--danger)">' + n.defectueux +
          '</strong> défectueux · ' + n.absent + ' absents · ' + n.non_teste + ' non testés';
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

  // ---------- Démontage : décisions, ensembles, origine ----------
  var formDem = document.querySelector('[data-demontage]');
  if (formDem) {
    var noeuds = Array.prototype.slice.call(formDem.querySelectorAll('[data-noeud]'));
    var decision = function (n) { var c = n.querySelector('input[type=radio]:checked'); return c ? c.value : (n.querySelector('input[type=hidden][name^=decision_]') || {}).value; };
    var choisir = function (n, v) { var r = n.querySelector('input[type=radio][value="' + v + '"]'); if (r) { r.checked = true; } };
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
        resumeDem.innerHTML = '<strong>' + (vente + ensemble + interne) + '</strong> pièce(s) et QR code(s) : <strong>' + vente +
          '</strong> à vendre, ' + ensemble + ' dans un ensemble, ' + interne + ' gardées';
      }
      if (blocPreuve) {
        blocPreuve.classList.toggle('panneau-accent', apple);
        var champ = blocPreuve.querySelector('input[name=preuve_origine]');
        if (champ) { champ.required = apple; }
      }
    };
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
        if (!r.ok) { alert(r.message || 'Envoi impossible.'); }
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
