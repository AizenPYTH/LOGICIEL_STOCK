/* Petits outils communs aux pages du PC. */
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
  var tampon = '', dernier = 0;
  document.addEventListener('keydown', function (e) {
    var cible = e.target;
    if (cible && /^(INPUT|TEXTAREA|SELECT)$/.test(cible.tagName)) { return; }
    if (e.ctrlKey || e.altKey || e.metaKey) { return; }
    var maintenant = Date.now();
    if (maintenant - dernier > 80) { tampon = ''; }
    dernier = maintenant;
    if (e.key === 'Enter') {
      if (tampon.length >= 4) {
        e.preventDefault();
        var champ = document.querySelector('[data-scan-global]');
        if (champ) { champ.value = tampon; champ.form.submit(); }
      }
      tampon = '';
    } else if (e.key.length === 1) {
      tampon += e.key;
    }
  });
})();
