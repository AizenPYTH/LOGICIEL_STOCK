// Scanner natif : la caméra de l'iPhone lit les QR des pièces et des bacs, comme la douchette Zebra.
import { CameraView, useCameraPermissions } from 'expo-camera';
import * as Haptics from 'expo-haptics';
import { useRef, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { base, entetes, Pc } from '../connexion';
import { c, rayon } from '../theme';

type Mode = 'rechercher' | 'ranger' | 'commande' | 'sortie';
const MODES: { id: Mode; titre: string; aide: string }[] = [
  { id: 'rechercher', titre: 'Chercher', aide: 'Scannez une pièce, un bac ou un Mac : sa fiche s’affiche.' },
  { id: 'ranger', titre: 'Ranger', aide: 'Scannez le BAC, puis les pièces à mettre dedans.' },
  { id: 'commande', titre: 'Préparer', aide: 'Scannez la pièce d’une vente : le logiciel vérifie que c’est la bonne.' },
  { id: 'sortie', titre: 'Sortie', aide: 'Scannez une pièce vendue hors eBay pour la sortir du stock.' },
];

type Reponse = { ok: boolean; message?: string; action?: string; carte?: { code: string; titre?: string; url?: string; infos?: [string, string][]; statut_texte?: string } | null };

export function Scanner({ pc, operateur, ouvrir }: { pc: Pc; operateur: string; ouvrir: (chemin: string) => void }) {
  const [permission, demander] = useCameraPermissions();
  const [mode, setMode] = useState<Mode>('rechercher');
  const [bac, setBac] = useState<string | null>(null);
  const [rep, setRep] = useState<Reponse | null>(null);
  const [lampe, setLampe] = useState(false);
  const enCours = useRef(false);
  const dernier = useRef({ code: '', quand: 0 });

  async function lu(code: string) {
    const maintenant = Date.now();
    if (enCours.current || (code === dernier.current.code && maintenant - dernier.current.quand < 2500)) return;
    dernier.current = { code, quand: maintenant };
    enCours.current = true;
    try {
      const r = await fetch(base(pc) + '/api/scan', {
        method: 'POST', headers: entetes(operateur, true), body: JSON.stringify({ code, mode, bac }),
      });
      const d: Reponse = await r.json();
      setRep(d);
      if (d.ok && d.action === 'bac_actif' && d.carte) setBac(d.carte.code);
      Haptics.notificationAsync(d.ok ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Error);
    } catch {
      setRep({ ok: false, message: 'Le PC ne répond pas : vérifiez le Wi-Fi et que le logiciel est ouvert.' });
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
    } finally {
      setTimeout(() => { enCours.current = false; }, 700);
    }
  }

  if (!permission) return <View style={s.page} />;
  if (!permission.granted) {
    return (
      <View style={[s.page, s.centre]}>
        <Text style={s.titre}>Appareil photo</Text>
        <Text style={s.doux}>Pour lire les étiquettes, SNOWOLF a besoin de l’appareil photo.</Text>
        <Pressable style={s.primaire} onPress={demander}><Text style={s.primaireTexte}>Autoriser</Text></Pressable>
      </View>
    );
  }
  const infoMode = MODES.find((m) => m.id === mode)!;
  return (
    <View style={s.page}>
      <View style={s.modes}>
        {MODES.map((m) => (
          <Pressable key={m.id} onPress={() => { setMode(m.id); setRep(null); if (m.id !== 'ranger') setBac(null); }}
            style={[s.mode, mode === m.id && s.modeActif]}>
            <Text style={[s.modeTexte, mode === m.id && s.modeTexteActif]}>{m.titre}</Text>
          </Pressable>
        ))}
      </View>
      <View style={s.camera}>
        <CameraView style={StyleSheet.absoluteFill} facing="back" enableTorch={lampe} autofocus="on"
          barcodeScannerSettings={{ barcodeTypes: ['qr', 'code128', 'datamatrix', 'code39', 'ean13'] }}
          onBarcodeScanned={(r) => r.data && lu(r.data.trim())} />
        <View style={s.viseur} pointerEvents="none" />
        <Pressable style={s.lampe} onPress={() => setLampe(!lampe)}><Text style={s.lampeTexte}>{lampe ? 'Lampe ON' : 'Lampe'}</Text></Pressable>
      </View>
      <ScrollView style={s.bas} contentContainerStyle={{ gap: 10, paddingBottom: 30 }}>
        <Text style={s.doux}>{infoMode.aide}{mode === 'ranger' ? (bac ? `  Bac actif : ${bac}` : '  Aucun bac choisi.') : ''}</Text>
        {rep && (
          <View style={[s.carte, { borderColor: rep.ok ? c.ok : c.danger }]}>
            <Text style={[s.message, { color: rep.ok ? c.ok : c.danger }]}>{rep.message || (rep.ok ? 'OK' : 'Erreur')}</Text>
            {rep.carte?.titre ? <Text style={s.titreCarte}>{rep.carte.code} · {rep.carte.titre}</Text> : null}
            {rep.carte?.statut_texte ? <Text style={s.doux}>{rep.carte.statut_texte}</Text> : null}
            {(rep.carte?.infos || []).slice(0, 5).map(([k, v]) => (
              <Text key={k} style={s.info}><Text style={s.doux}>{k} : </Text>{v}</Text>
            ))}
            {rep.carte?.url ? (
              <Pressable style={s.secondaire} onPress={() => ouvrir(rep.carte!.url!)}>
                <Text style={s.secondaireTexte}>Ouvrir la fiche</Text>
              </Pressable>
            ) : null}
          </View>
        )}
      </ScrollView>
    </View>
  );
}

const s = StyleSheet.create({
  page: { flex: 1, backgroundColor: c.fond },
  centre: { alignItems: 'center', justifyContent: 'center', padding: 24, gap: 12 },
  titre: { color: c.texte, fontSize: 22, fontWeight: '700' },
  doux: { color: c.doux, fontSize: 14 },
  modes: { flexDirection: 'row', gap: 6, padding: 10 },
  mode: { flex: 1, paddingVertical: 10, borderRadius: 10, backgroundColor: c.surface, alignItems: 'center', borderWidth: 1, borderColor: c.bord },
  modeActif: { backgroundColor: c.accent, borderColor: c.accent },
  modeTexte: { color: c.doux, fontWeight: '600' },
  modeTexteActif: { color: '#fff' },
  camera: { height: 330, marginHorizontal: 10, borderRadius: rayon, overflow: 'hidden', backgroundColor: '#000' },
  viseur: { position: 'absolute', left: '18%', right: '18%', top: '18%', bottom: '18%', borderWidth: 2, borderColor: c.glacier, borderRadius: 18, opacity: 0.85 },
  lampe: { position: 'absolute', right: 10, bottom: 10, backgroundColor: 'rgba(10,18,38,.7)', paddingHorizontal: 12, paddingVertical: 8, borderRadius: 10 },
  lampeTexte: { color: c.texte, fontWeight: '600' },
  bas: { flex: 1, padding: 12 },
  carte: { backgroundColor: c.surface, borderRadius: rayon, borderWidth: 1, padding: 14, gap: 6 },
  message: { fontSize: 16, fontWeight: '700' },
  titreCarte: { color: c.texte, fontSize: 16, fontWeight: '600' },
  info: { color: c.texte, fontSize: 14 },
  primaire: { backgroundColor: c.accent, paddingHorizontal: 22, paddingVertical: 12, borderRadius: 12 },
  primaireTexte: { color: '#fff', fontWeight: '700' },
  secondaire: { marginTop: 6, borderWidth: 1, borderColor: c.bord, paddingVertical: 10, borderRadius: 10, alignItems: 'center' },
  secondaireTexte: { color: c.texte, fontWeight: '600' },
});
