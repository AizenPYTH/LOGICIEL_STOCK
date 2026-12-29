// Voix de Wolfy dans l'appli : les pages du logiciel utilisent la reconnaissance vocale du navigateur
// (window.SpeechRecognition). Dans l'appli, on la remplace par celle de l'iPhone, bien plus fiable :
// le script ci-dessous imite l'API du navigateur et passe par l'appli (postMessage ↔ injectJavaScript).
import { ExpoSpeechRecognitionModule } from 'expo-speech-recognition';

export const SCRIPT_VOIX = `
(function () {
  if (window.__snowolfVoix) { return; }
  window.__snowolfVoix = true;
  window.SNOWOLF_APPLI = true;
  var actuel = null;
  function envoyer(m) { window.ReactNativeWebView.postMessage(JSON.stringify(m)); }
  function Reco() { this.lang = 'fr-FR'; this.continuous = false; this.interimResults = false;
    this.onresult = null; this.onerror = null; this.onend = null; this.onstart = null; this._finals = []; }
  Reco.prototype.start = function () {
    if (actuel && actuel !== this) { var a = actuel; actuel = null; if (a.onend) { a.onend({}); } }
    actuel = this; this._finals = [];
    envoyer({ type: 'voix', action: 'start', lang: this.lang || 'fr-FR', interim: !!this.interimResults });
  };
  Reco.prototype.stop = function () { envoyer({ type: 'voix', action: 'stop' }); };
  Reco.prototype.abort = function () { envoyer({ type: 'voix', action: 'abort' }); };
  Reco.prototype.addEventListener = function (n, f) { this['on' + n] = f; };
  window.__snowolfVoixEvent = function (ev) {
    var r = actuel; if (!r) { return; }
    if (ev.type === 'start' && r.onstart) { r.onstart({}); }
    if (ev.type === 'result') {
      var res = { 0: { transcript: ev.texte, confidence: 1 }, length: 1, isFinal: !!ev.final };
      var liste = r._finals.slice(); liste.push(res);
      if (ev.final) { r._finals.push(res); }
      var resultats = { length: liste.length };
      for (var i = 0; i < liste.length; i++) { resultats[i] = liste[i]; }
      if (r.onresult) { r.onresult({ resultIndex: liste.length - 1, results: resultats }); }
    }
    if (ev.type === 'error' && r.onerror) { r.onerror({ error: ev.erreur }); }
    if (ev.type === 'end') { actuel = null; if (r.onend) { r.onend({}); } }
  };
  window.SpeechRecognition = Reco;
  window.webkitSpeechRecognition = Reco;
})();
true;
`;

export type Page = { injectJavaScript: (js: string) => void };
type Cible = { current: Page | null };
let cible: Cible | null = null;
let branche = false;

function versPage(ev: Record<string, unknown>) {
  cible?.current?.injectJavaScript(`window.__snowolfVoixEvent && window.__snowolfVoixEvent(${JSON.stringify(ev)}); true;`);
}

function brancher() {
  if (branche) return;
  branche = true;
  ExpoSpeechRecognitionModule.addListener('start', () => versPage({ type: 'start' }));
  ExpoSpeechRecognitionModule.addListener('end', () => versPage({ type: 'end' }));
  ExpoSpeechRecognitionModule.addListener('result', (e) => {
    const texte = e.results?.[0]?.transcript ?? '';
    if (texte) versPage({ type: 'result', texte, final: e.isFinal });
  });
  ExpoSpeechRecognitionModule.addListener('error', (e) => {
    // « no-speech » : rien entendu, la page relance l'écoute toute seule.
    versPage({ type: 'error', erreur: e.error === 'not-allowed' ? 'not-allowed' : e.error });
  });
}

/** Message reçu d'une page : démarrer / arrêter l'écoute avec le micro de l'iPhone (ou du casque). */
export async function traiterMessage(m: { action?: string; lang?: string; interim?: boolean }, page: Cible) {
  brancher();
  if (m.action === 'start') {
    cible = page;
    const perm = await ExpoSpeechRecognitionModule.requestPermissionsAsync();
    if (!perm.granted) {
      versPage({ type: 'error', erreur: 'not-allowed' });
      versPage({ type: 'end' });
      return;
    }
    ExpoSpeechRecognitionModule.start({
      lang: m.lang || 'fr-FR',
      interimResults: !!m.interim,
      continuous: false,
      addsPunctuation: true,
      contextualStrings: ['Wolfy', 'grade A', 'grade B', 'grade C', 'suivant', 'top case', 'charnière', 'pixel mort'],
      iosCategory: { category: 'playAndRecord', categoryOptions: ['defaultToSpeaker', 'allowBluetooth'], mode: 'default' },
    });
  } else if (m.action === 'stop') {
    ExpoSpeechRecognitionModule.stop();
  } else if (m.action === 'abort') {
    ExpoSpeechRecognitionModule.abort();
  }
}
