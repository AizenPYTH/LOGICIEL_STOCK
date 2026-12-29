// SNOWOLF sur iPhone : le PC est trouvé tout seul sur le Wi-Fi ; Scanner et Studio sont natifs,
// les autres pages viennent du logiciel (toujours à jour), avec la voix de l'iPhone pour Wolfy.
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useState } from 'react';
import { Image, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { operateur as lireOperateur, Pc, pcRetenu, retenirOperateur, retenirPc, verifier } from './src/connexion';
import { Connexion } from './src/ecrans/Connexion';
import { Reglages } from './src/ecrans/Reglages';
import { Scanner } from './src/ecrans/Scanner';
import { Studio } from './src/ecrans/Studio';
import { Web } from './src/ecrans/Web';
import { c } from './src/theme';

SplashScreen.preventAutoHideAsync().catch(() => undefined);

type Onglet = 'accueil' | 'wolfy' | 'scanner' | 'studio' | 'controle' | 'reglages';
const ONGLETS: { id: Onglet; titre: string; chemin?: string }[] = [
  { id: 'accueil', titre: 'Aujourd’hui', chemin: '/' },
  { id: 'wolfy', titre: 'Wolfy', chemin: '/assistant' },
  { id: 'scanner', titre: 'Scanner' },
  { id: 'studio', titre: 'Studio' },
  { id: 'controle', titre: 'Contrôle', chemin: '/controle' },
];

export default function App() {
  const [pret, setPret] = useState(false);
  const [pc, setPc] = useState<Pc | null>(null);
  const [nom, setNom] = useState('');
  const [onglet, setOnglet] = useState<Onglet>('accueil');
  const [vus, setVus] = useState<Set<Onglet>>(new Set(['accueil']));
  const [adresseAccueil, setAdresseAccueil] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      setNom(await lireOperateur());
      const retenu = await pcRetenu();
      if (retenu && (await verifier(retenu))) setPc(retenu);   // sinon : recherche sur le Wi-Fi
      setPret(true);
      SplashScreen.hideAsync().catch(() => undefined);
    })();
  }, []);

  function aller(o: Onglet) {
    setOnglet(o);
    setVus((v) => new Set(v).add(o));
  }
  function ouvrir(chemin: string) {
    setAdresseAccueil(chemin + (chemin.includes('?') ? '&' : '?') + 't=' + Date.now());
    aller('accueil');
  }

  if (!pret) return <View style={{ flex: 1, backgroundColor: c.fond }} />;
  return (
    <SafeAreaProvider>
      <StatusBar style="light" />
      <SafeAreaView style={s.page} edges={['top', 'bottom']}>
        {!pc ? (
          <Connexion choisir={(p) => { retenirPc(p); setPc(p); }} />
        ) : (
          <>
            <View style={s.tete}>
              <Image source={require('./assets/logo.png')} style={s.logo} />
              <Text style={s.marque}>SNOWOLF</Text>
              <View style={{ flex: 1 }} />
              <Pressable onPress={() => aller('reglages')} hitSlop={12}>
                <Text style={[s.reglages, onglet === 'reglages' && { color: c.glacier }]}>Réglages</Text>
              </Pressable>
            </View>
            <View style={{ flex: 1 }}>
              {ONGLETS.filter((o) => o.chemin && vus.has(o.id)).map((o) => (
                <View key={o.id} style={[StyleSheet.absoluteFill, { display: onglet === o.id ? 'flex' : 'none' }]}>
                  <Web pc={pc} chemin={o.chemin!} operateur={nom} versNatif={aller}
                    versAdresse={o.id === 'accueil' ? adresseAccueil : null} />
                </View>
              ))}
              {onglet === 'scanner' && <Scanner pc={pc} operateur={nom} ouvrir={ouvrir} />}
              {onglet === 'studio' && <Studio pc={pc} operateur={nom} />}
              {onglet === 'reglages' && (
                <Reglages pc={pc} operateur={nom} ouvrir={ouvrir}
                  changerOperateur={(n) => { setNom(n); retenirOperateur(n); }}
                  changerPc={() => { retenirPc(null); setPc(null); }} />
              )}
            </View>
            <View style={s.barre}>
              {ONGLETS.map((o) => (
                <Pressable key={o.id} style={s.onglet} onPress={() => aller(o.id)}>
                  <View style={[s.point, onglet === o.id && s.pointActif]} />
                  <Text style={[s.ongletTexte, onglet === o.id && s.ongletActif]}>{o.titre}</Text>
                </Pressable>
              ))}
            </View>
          </>
        )}
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const s = StyleSheet.create({
  page: { flex: 1, backgroundColor: c.fond },
  tete: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 14, paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: c.bord },
  logo: { width: 28, height: 28 },
  marque: { color: c.texte, fontWeight: '800', fontSize: 16, letterSpacing: 1.5 },
  reglages: { color: c.doux, fontWeight: '600' },
  barre: { flexDirection: 'row', borderTopWidth: 1, borderTopColor: c.bord, backgroundColor: c.fond2, paddingTop: 8, paddingBottom: 4 },
  onglet: { flex: 1, alignItems: 'center', gap: 5 },
  point: { width: 22, height: 3, borderRadius: 2, backgroundColor: 'transparent' },
  pointActif: { backgroundColor: c.glacier },
  ongletTexte: { color: c.doux, fontSize: 12, fontWeight: '600' },
  ongletActif: { color: c.texte },
});
