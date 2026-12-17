/* Envoi de photos d'une pièce (PC et téléphone Zebra).
 * Chaque photo est réduite (1600 px max, JPEG 90 %) dans le navigateur avant l'envoi :
 * plus rapide sur le Wi-Fi, et au bon format pour eBay (500 px minimum, 12 Mo maximum).
 */
(function () {
  'use strict';

  function reduire(fichier, maximum) {
    if (!window.createImageBitmap) { return Promise.resolve(fichier); }
    return createImageBitmap(fichier).then(function (img) {
      var max = maximum || 1600, r = Math.min(1, max / Math.max(img.width, img.height));
      var c = document.createElement('canvas');
      c.width = Math.round(img.width * r);
      c.height = Math.round(img.height * r);
      var ctx = c.getContext('2d');
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(img, 0, 0, c.width, c.height);
      return new Promise(function (ok) { c.toBlob(function (b) { ok(b || fichier); }, 'image/jpeg', 0.9); });
    }).catch(function () { return fichier; });
  }

  function envoyer(url, fichiers, progression) {
    var liste = Array.prototype.slice.call(fichiers || []);
    var donnees = new FormData();
    var i = 0;
    function suivante() {
      if (i >= liste.length) { return Promise.resolve(); }
      var f = liste[i++];
      if (progression) { progression(i, liste.length); }
      return reduire(f).then(function (b) {
        donnees.append('photos', b, (f.name || 'photo').replace(/\.[^.]+$/, '') + '.jpg');
        return suivante();
      });
    }
    return suivante().then(function () {
      return fetch(url, {
        method: 'POST', body: donnees, credentials: 'same-origin',
        headers: { 'Accept': 'application/json', 'X-Requested-With': 'fetch' }
      });
    }).then(function (r) {
      return r.json().catch(function () { return { ok: false, message: 'Réponse illisible (' + r.status + ')' }; });
    }).catch(function () {
      return { ok: false, message: 'Envoi impossible : vérifiez le Wi-Fi.' };
    });
  }

  window.StockPhotos = { reduire: reduire, envoyer: envoyer };
})();
