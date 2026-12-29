// Une page du logiciel (Aujourd'hui, Wolfy, Contrôle…) dans l'appli, avec la voix de l'iPhone.
import { ComponentType, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import WebViewNatif from 'react-native-webview';

// Les types de react-native-webview (iOS & Android & Windows réunis) se contredisent avec TypeScript 6 :
// on garde le composant tel quel, sans ses types (les propriétés utilisées sont celles de la doc iOS).
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const WebView = WebViewNatif as unknown as ComponentType<any>;
type Evenement = { nativeEvent: { data: string; description?: string } };
import { base, cookieNom, Pc } from '../connexion';
import { c } from '../theme';
import { Page, SCRIPT_VOIX, traiterMessage } from '../voix';

type Props = {
  pc: Pc;
  chemin: string;
  operateur: string;
  /** Une page du logiciel veut le scanner ou le studio : l'appli ouvre son écran natif à la place. */
  versNatif: (ecran: 'scanner' | 'studio') => void;
  versAdresse?: string | null;
};

export function Web({ pc, chemin, operateur, versNatif, versAdresse }: Props) {
  const vue = useRef<Page>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const racine = base(pc);
  const nom = cookieNom(operateur);
  const avant = (nom ? `document.cookie = 'operateur=${nom}; path=/; max-age=31536000';` : '') + SCRIPT_VOIX;

  if (erreur) {
    return (
      <View style={s.centre}>
        <Text style={s.titre}>Le PC ne répond pas</Text>
        <Text style={s.doux}>{erreur}</Text>
        <Pressable style={s.bouton} onPress={() => { setErreur(null); }}>
          <Text style={s.boutonTexte}>Réessayer</Text>
        </Pressable>
      </View>
    );
  }
  return (
    <WebView
      ref={vue}
      key={versAdresse || chemin}
      source={{ uri: racine + (versAdresse || chemin) }}
      style={{ flex: 1, backgroundColor: c.fond }}
      injectedJavaScriptBeforeContentLoaded={avant}
      onMessage={(e: Evenement) => {
        try {
          const m = JSON.parse(e.nativeEvent.data);
          if (m.type === 'voix') traiterMessage(m, vue);
        } catch {
          // message d'une autre origine : ignoré
        }
      }}
      onShouldStartLoadWithRequest={(r: { url: string }) => {
        if (!r.url.startsWith(racine)) return false;               // jamais d'autre site dans l'appli
        const p = r.url.slice(racine.length);
        if (p === '/scan' || p.startsWith('/scan?')) { versNatif('scanner'); return false; }
        if (p === '/studio' || p.startsWith('/studio?')) { versNatif('studio'); return false; }
        return true;
      }}
      onError={(e: Evenement) => setErreur(e.nativeEvent.description || 'Vérifiez le Wi-Fi et que le logiciel est ouvert sur le PC.')}
      startInLoadingState
      renderLoading={() => <View style={s.centre}><ActivityIndicator color={c.glacier} /></View>}
      pullToRefreshEnabled
      allowsBackForwardNavigationGestures
      allowsInlineMediaPlayback
      mediaPlaybackRequiresUserAction={false}
      keyboardDisplayRequiresUserAction={false}
      setSupportMultipleWindows={false}
      decelerationRate="normal"
    />
  );
}

const s = StyleSheet.create({
  centre: { ...StyleSheet.absoluteFill, alignItems: 'center', justifyContent: 'center', backgroundColor: c.fond, padding: 24, gap: 10 },
  titre: { color: c.texte, fontSize: 20, fontWeight: '700' },
  doux: { color: c.doux, textAlign: 'center' },
  bouton: { marginTop: 10, backgroundColor: c.accent, paddingHorizontal: 22, paddingVertical: 12, borderRadius: 12 },
  boutonTexte: { color: '#fff', fontWeight: '700' },
});
