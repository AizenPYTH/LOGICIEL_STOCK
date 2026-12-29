// Réglages : nom de l'opérateur (écrit dans l'historique), PC utilisé, raccourcis vers les autres pages.
import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { Pc } from '../connexion';
import { c, rayon } from '../theme';

const PAGES: [string, string][] = [
  ['Palettes', '/lots'], ['MacBook', '/macs'], ['Pièces', '/pieces'], ['Rangement', '/rangement'],
  ['Prêt à publier', '/pret-a-publier'], ['Annonces eBay', '/ebay'], ['Ventes', '/ventes'], ['Rentabilité', '/rentabilite'],
];

type Props = { pc: Pc; operateur: string; changerOperateur: (n: string) => void; changerPc: () => void; ouvrir: (chemin: string) => void };

export function Reglages({ pc, operateur, changerOperateur, changerPc, ouvrir }: Props) {
  const [nom, setNom] = useState(operateur);
  return (
    <ScrollView style={s.page} contentContainerStyle={{ padding: 16, gap: 14, paddingBottom: 40 }}>
      <Text style={s.titre}>Réglages</Text>
      <View style={s.carte}>
        <Text style={s.libelle}>Opérateur</Text>
        <TextInput style={s.champ} value={nom} onChangeText={setNom} placeholder="Votre prénom" placeholderTextColor={c.doux}
          onEndEditing={() => changerOperateur(nom)} autoCorrect={false} />
        <Text style={s.doux}>Écrit dans l’historique de chaque action faite depuis l’iPhone.</Text>
      </View>
      <View style={s.carte}>
        <Text style={s.libelle}>PC connecté</Text>
        <Text style={s.valeur}>{pc.adresse}{pc.version ? ` · version ${pc.version}` : ''}</Text>
        <Pressable style={s.secondaire} onPress={changerPc}><Text style={s.secondaireTexte}>Changer de PC</Text></Pressable>
      </View>
      <View style={s.carte}>
        <Text style={s.libelle}>Autres pages du logiciel</Text>
        <View style={s.grille}>
          {PAGES.map(([t, ch]) => (
            <Pressable key={ch} style={s.page2} onPress={() => ouvrir(ch)}><Text style={s.secondaireTexte}>{t}</Text></Pressable>
          ))}
        </View>
      </View>
    </ScrollView>
  );
}

const s = StyleSheet.create({
  page: { flex: 1, backgroundColor: c.fond },
  titre: { color: c.texte, fontSize: 26, fontWeight: '800' },
  carte: { backgroundColor: c.surface, borderRadius: rayon, borderWidth: 1, borderColor: c.bord, padding: 14, gap: 8 },
  libelle: { color: c.doux, fontSize: 12, fontWeight: '700', textTransform: 'uppercase', letterSpacing: 1 },
  valeur: { color: c.texte, fontSize: 16 },
  doux: { color: c.doux, fontSize: 13 },
  champ: { backgroundColor: c.fond2, color: c.texte, borderRadius: 10, borderWidth: 1, borderColor: c.bord, padding: 12, fontSize: 16 },
  secondaire: { borderWidth: 1, borderColor: c.bord, paddingVertical: 10, borderRadius: 10, alignItems: 'center' },
  secondaireTexte: { color: c.texte, fontWeight: '600' },
  grille: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  page2: { width: '48%', borderWidth: 1, borderColor: c.bord, paddingVertical: 12, borderRadius: 10, alignItems: 'center', backgroundColor: c.fond2 },
});
