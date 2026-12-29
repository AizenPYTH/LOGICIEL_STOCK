// Premier lancement (ou PC changé) : l'appli cherche toute seule le PC SNOWOLF sur le Wi-Fi.
import { useEffect, useState } from 'react';
import { ActivityIndicator, Image, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { chercher, Pc, verifier } from '../connexion';
import { c, rayon } from '../theme';

export function Connexion({ choisir }: { choisir: (pc: Pc) => void }) {
  const [etat, setEtat] = useState<'cherche' | 'fini'>('cherche');
  const [progres, setProgres] = useState(0);
  const [trouves, setTrouves] = useState<Pc[]>([]);
  const [manuel, setManuel] = useState('');
  const [erreur, setErreur] = useState('');

  async function lancer() {
    setEtat('cherche'); setProgres(0); setErreur('');
    const liste = await chercher(setProgres);
    setTrouves(liste); setEtat('fini');
    if (liste.length === 1) choisir(liste[0]);        // un seul PC : on y va directement
  }
  useEffect(() => { lancer(); }, []);

  async function essayerManuel() {
    const adresse = manuel.trim().replace(/^https?:\/\//, '').replace(/[:/].*$/, '');
    if (!adresse) return;
    const pc = { adresse };
    if (await verifier(pc)) choisir(pc);
    else setErreur(`Aucun logiciel SNOWOLF à l'adresse ${adresse}.`);
  }

  return (
    <View style={s.page}>
      <Image source={require('../../assets/logo.png')} style={s.logo} />
      <Text style={s.titre}>SNOWOLF</Text>
      {etat === 'cherche' ? (
        <View style={s.bloc}>
          <ActivityIndicator color={c.glacier} />
          <Text style={s.doux}>Recherche du PC sur le Wi-Fi… {Math.round(progres * 100)} %</Text>
        </View>
      ) : (
        <View style={s.bloc}>
          {trouves.length === 0 ? (
            <Text style={s.doux}>Aucun PC trouvé. Vérifiez que l’iPhone est sur le même Wi-Fi que le PC et que le logiciel y est ouvert.</Text>
          ) : (
            trouves.map((pc) => (
              <Pressable key={pc.adresse} style={s.pc} onPress={() => choisir(pc)}>
                <Text style={s.pcTitre}>{pc.demo ? 'PC de démonstration' : 'PC SNOWOLF'}</Text>
                <Text style={s.doux}>{pc.adresse}{pc.version ? ` · version ${pc.version}` : ''}</Text>
              </Pressable>
            ))
          )}
          <Pressable style={s.secondaire} onPress={lancer}><Text style={s.secondaireTexte}>Chercher à nouveau</Text></Pressable>
        </View>
      )}
      <View style={s.manuel}>
        <TextInput style={s.champ} placeholder="Ou l’adresse du PC (ex. 192.168.1.20)" placeholderTextColor={c.doux}
          value={manuel} onChangeText={setManuel} keyboardType="numbers-and-punctuation" autoCapitalize="none" autoCorrect={false}
          onSubmitEditing={essayerManuel} returnKeyType="go" />
        {erreur ? <Text style={{ color: c.danger }}>{erreur}</Text> : null}
      </View>
    </View>
  );
}

const s = StyleSheet.create({
  page: { flex: 1, backgroundColor: c.fond, alignItems: 'center', justifyContent: 'center', padding: 24, gap: 14 },
  logo: { width: 96, height: 96 },
  titre: { color: c.texte, fontSize: 30, fontWeight: '800', letterSpacing: 2 },
  bloc: { width: '100%', alignItems: 'center', gap: 12, marginTop: 10 },
  doux: { color: c.doux, textAlign: 'center' },
  pc: { width: '100%', backgroundColor: c.surface, borderRadius: rayon, borderWidth: 1, borderColor: c.bord, padding: 16 },
  pcTitre: { color: c.texte, fontSize: 17, fontWeight: '700' },
  secondaire: { borderWidth: 1, borderColor: c.bord, paddingVertical: 10, paddingHorizontal: 18, borderRadius: 12 },
  secondaireTexte: { color: c.texte, fontWeight: '600' },
  manuel: { width: '100%', gap: 6, marginTop: 20 },
  champ: { backgroundColor: c.fond2, color: c.texte, borderRadius: 12, borderWidth: 1, borderColor: c.bord, padding: 14, fontSize: 16 },
});
