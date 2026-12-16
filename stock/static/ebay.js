/* Éditeur d'annonce eBay : catégorie, caractéristiques pré-remplies, aperçu. */
(function () {
  'use strict';
  var form = document.getElementById('form-annonce');
  if (!form) { return; }
  // Éditeur d'une pièce (data-piece) ou d'un produit vendu en quantité (data-produit).
  var cible = form.hasAttribute('data-produit') ? 'produit=' + encodeURIComponent(form.getAttribute('data-produit'))
    : 'piece=' + encodeURIComponent(form.getAttribute('data-piece'));
  var urlAspects = form.getAttribute('data-url-aspects');
  var urlCategories = form.getAttribute('data-url-categories');
  var champCat = document.getElementById('categorie_id');
  var champCatNom = document.getElementById('categorie_nom');
  var zone = document.getElementById('aspects');
  var zonePlus = document.getElementById('aspects-facultatifs');
  var details = document.getElementById('aspects-plus');
  var etatAspects = document.getElementById('aspects-etat');
  var selectEtat = document.getElementById('etat');
  var titre = document.getElementById('titre');
  var prix = document.getElementById('prix');
  var description = document.getElementById('description');

  function echapper(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // ---------- Aperçu ----------
  var compteur = document.querySelector('[data-compteur-pour="titre"]');
  function majApercu() {
    var n = titre.value.length;
    compteur.textContent = n + ' / 80';
    compteur.classList.toggle('trop', n > 80);
    document.getElementById('apercu-titre').textContent = titre.value || 'Titre de l\'annonce';
    var p = parseFloat((prix.value || '').replace(',', '.').replace(/[^\d.]/g, ''));
    document.getElementById('apercu-prix').textContent = isNaN(p) ? '— €' : p.toFixed(2).replace('.', ',') + ' €';
    document.getElementById('apercu-etat').textContent = (window.ETATS_LIBELLES || {})[selectEtat.value] || '';
  }
  [titre, prix, selectEtat].forEach(function (c) { c.addEventListener('input', majApercu); c.addEventListener('change', majApercu); });
  majApercu();

  var cadre = document.getElementById('apercu-description');
  function majDescription() { if (cadre) { cadre.srcdoc = description.value; } }
  description.addEventListener('input', majDescription);
  majDescription();

  // ---------- Caractéristiques ----------
  var compteurListes = 0;
  function ligneAspect(a) {
    var id = 'asp' + (compteurListes++);
    var liste = '';
    var champ;
    if (a.liste_fermee && a.valeurs && a.valeurs.length) {
      champ = '<select id="' + id + '" name="aspect_valeur"><option value="">—</option>' + a.valeurs.map(function (v) {
        return '<option' + (v === a.valeur ? ' selected' : '') + '>' + echapper(v) + '</option>';
      }).join('') + '</select>';
    } else {
      if (a.valeurs && a.valeurs.length) {
        liste = '<datalist id="' + id + 'l">' + a.valeurs.map(function (v) { return '<option value="' + echapper(v) + '">'; }).join('') + '</datalist>';
      }
      champ = '<input id="' + id + '" type="text" name="aspect_valeur" value="' + echapper(a.valeur) + '"' +
        (liste ? ' list="' + id + 'l"' : '') + (a.obligatoire ? ' data-obligatoire' : '') + ' autocomplete="off">';
    }
    return '<div><label for="' + id + '">' + echapper(a.nom) + (a.obligatoire ? ' <span style="color:var(--marque)">*</span>' : '') +
      (a.multiple ? ' <span class="muet">(plusieurs)</span>' : '') + '</label>' +
      '<input type="hidden" name="aspect_nom" value="' + echapper(a.nom) + '">' + champ + liste + '</div>';
  }

  function chargerAspects() {
    var cat = champCat.value;
    etatAspects.textContent = 'Chargement…';
    zone.innerHTML = '<span class="chargement">Lecture des caractéristiques de la catégorie…</span>';
    fetch(urlAspects + '?' + cible + '&categorie=' + encodeURIComponent(cat), { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var principales = d.aspects.filter(function (a) { return a.obligatoire || a.recommande || a.valeur; });
        var autres = d.aspects.filter(function (a) { return !(a.obligatoire || a.recommande || a.valeur); });
        principales.sort(function (x, y) { return (y.obligatoire ? 1 : 0) - (x.obligatoire ? 1 : 0); });
        zone.innerHTML = principales.map(ligneAspect).join('');
        zonePlus.innerHTML = autres.map(ligneAspect).join('');
        details.hidden = !autres.length;
        var nbOblig = d.aspects.filter(function (a) { return a.obligatoire; }).length;
        etatAspects.textContent = d.ok ? (nbOblig + ' obligatoire' + (nbOblig > 1 ? 's' : '')) : 'hors ligne';
        if (!d.ok && d.message) {
          zone.insertAdjacentHTML('afterbegin', '<p class="aide" style="grid-column:1/-1;margin:0 0 6px">' + echapper(d.message) +
            ' — caractéristiques de base proposées.</p>');
        }
        if (d.etats && d.etats.length) {
          Array.prototype.forEach.call(selectEtat.options, function (o) {
            o.disabled = d.etats.indexOf(o.value) === -1;
          });
          if (selectEtat.selectedOptions[0] && selectEtat.selectedOptions[0].disabled) {
            var repli = d.etats.indexOf('USED_EXCELLENT') !== -1 ? 'USED_EXCELLENT' : d.etats[0];
            selectEtat.value = repli;
            majApercu();
          }
        }
      })
      .catch(function () {
        zone.innerHTML = '<p class="aide">Impossible de lire les caractéristiques.</p>';
        etatAspects.textContent = 'erreur';
      });
  }

  function choisirCategorie(id, nom) {
    champCat.value = id;
    champCatNom.value = nom || '';
    document.getElementById('categorie-affichee').textContent = nom || 'catégorie ' + id;
    document.getElementById('categorie-id-affiche').textContent = id;
    document.querySelectorAll('#suggestions-categories .puce').forEach(function (p) {
      p.classList.toggle('actif', p.getAttribute('data-id') === id);
    });
    chargerAspects();
  }

  var boutonChercher = document.getElementById('chercher-categorie');
  var champRecherche = document.getElementById('recherche-categorie');
  var suggestions = document.getElementById('suggestions-categories');
  function chercher() {
    suggestions.innerHTML = '<span class="chargement">Recherche…</span>';
    fetch(urlCategories + '?q=' + encodeURIComponent(champRecherche.value), { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d.ok) { suggestions.innerHTML = '<span class="aide">' + echapper(d.message) + '</span>'; return; }
        if (!d.categories.length) { suggestions.innerHTML = '<span class="aide">Aucune suggestion.</span>'; return; }
        suggestions.innerHTML = d.categories.map(function (c) {
          return '<button type="button" class="puce' + (c.id === champCat.value ? ' actif' : '') + '" data-id="' + echapper(c.id) +
            '" data-nom="' + echapper(c.nom) + '" title="' + echapper(c.chemin) + '">' + echapper(c.nom) + ' <span class="code">' + echapper(c.id) + '</span></button>';
        }).join('');
      })
      .catch(function () { suggestions.innerHTML = '<span class="aide">Recherche impossible.</span>'; });
  }
  boutonChercher.addEventListener('click', chercher);
  champRecherche.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); chercher(); } });
  suggestions.addEventListener('click', function (e) {
    var b = e.target.closest('.puce');
    if (b) { choisirCategorie(b.getAttribute('data-id'), b.getAttribute('data-nom')); }
  });
  var manuelle = document.getElementById('categorie-manuelle');
  manuelle.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); if (/^\d+$/.test(manuelle.value.trim())) { choisirCategorie(manuelle.value.trim(), ''); } }
  });
  manuelle.addEventListener('change', function () {
    if (/^\d+$/.test(manuelle.value.trim())) { choisirCategorie(manuelle.value.trim(), ''); }
  });

  // Empêche la publication si une caractéristique obligatoire est vide (eBay la refuserait).
  form.addEventListener('submit', function (e) {
    var bouton = e.submitter;
    if (!bouton || bouton.value !== 'publier') { return; }
    var vides = Array.prototype.filter.call(form.querySelectorAll('[data-obligatoire]'), function (c) { return !c.value.trim(); });
    if (vides.length) {
      e.preventDefault();
      vides[0].focus();
      vides.forEach(function (c) { c.style.borderColor = 'var(--danger)'; });
      return;
    }
    bouton.disabled = true;
    bouton.innerHTML = '<span class="chargement" style="color:inherit">Publication en cours…</span>';
    var cache = document.createElement('input');
    cache.type = 'hidden'; cache.name = 'action'; cache.value = 'publier';
    form.appendChild(cache);
  });

  chargerAspects();
})();
