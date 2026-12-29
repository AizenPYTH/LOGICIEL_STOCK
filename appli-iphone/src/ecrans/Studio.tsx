// Studio photo natif : iPhone posé sur un support. 1re photo = l'étiquette (la pièce est reconnue),
// les suivantes sont rangées sur cette pièce. Déclenchement : bouton, ou Espace / pédale sur le PC.
import { CameraView, useCameraPermissions } from 'expo-camera';
import * as Haptics from 'expo-haptics';
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import { useKeepAwake } from 'expo-keep-awake';
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { base, entetes, Pc } from '../connexion';
import { c, rayon } from '../theme';

type Piece = { code: string; nom: string; photos: number };

async function reduire(uri: string): Promise<string> {
  const ctx = ImageManipulator.manipulate(uri);
  ctx.resize({ width: 2000 });
  const image = await ctx.renderAsync();
  const r = await image.saveAsync({ compress: 0.85, format: SaveFormat.JPEG });
  return r.uri;
}

export function Studio({ pc, operateur }: { pc: Pc; operateur: string }) {
  useKeepAwake();
  const [permission, demander] = useCameraPermissions();
  const camera = useRef<CameraView>(null);
  const [piece, setPiece] = useState<Piece | null>(null);
  const [message, setMessage] = useState('Photographiez d’abord l’étiquette de la pièce.');
  const [erreur, setErreur] = useState(false);
  const [occupe, setOccupe] = useState(false);
  const [flash, setFlash] = useState(false);
  const pieceRef = useRef<Piece | null>(null);
  pieceRef.current = piece;
  const occupeRef = useRef(false);

  async function prendre() {
    if (occupeRef.current || !camera.current) return;
    occupeRef.current = true; setOccupe(true);
    setFlash(true); setTimeout(() => setFlash(false), 140);
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
    try {
      const photo = await camera.current.takePictureAsync({ quality: 0.92, skipProcessing: false });
      if (!photo) throw new Error('photo');
      const uri = await reduire(photo.uri);
      const p = pieceRef.current;
      const donnees = new FormData();
      if (!p) {
        donnees.append('photo', { uri, name: 'etiquette.jpg', type: 'image/jpeg' } as unknown as Blob);
        const r = await fetch(base(pc) + '/api/studio/identifier', { method: 'POST', headers: entetes(operateur), body: donnees });
        const d = await r.json();
        if (d.ok && d.piece) {
          setPiece({ code: d.piece.code, nom: d.piece.nom, photos: d.piece.photos });
          setMessage(`${d.piece.code} reconnue. Prenez maintenant les photos de la pièce.`); setErreur(false);
          Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
        } else {
          setMessage(d.message || 'Aucune étiquette lue : approchez l’étiquette, bien à plat et éclairée.'); setErreur(true);
          Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
        }
      } else {
        donnees.append('photos', { uri, name: `${p.code}.jpg`, type: 'image/jpeg' } as unknown as Blob);
        const r = await fetch(base(pc) + `/pieces/${encodeURIComponent(p.code)}/photos`, { method: 'POST', headers: entetes(operateur), body: donnees });
        const d = await r.json();
        setMessage(d.message || (d.ok ? 'Photo ajoutée.' : 'Photo refusée.')); setErreur(!d.ok);
        if (d.ok) setPiece({ ...p, photos: d.total ?? p.photos + 1 });
      }
    } catch {
      setMessage('Le PC ne répond pas : vérifiez le Wi-Fi et que le logiciel est ouvert.'); setErreur(true);
    } finally {
      occupeRef.current = false; setOccupe(false);
    }
  }

  // Espace ou pédale sur le PC : le logiciel incrémente un compteur, l'iPhone prend la photo.
  useEffect(() => {
    let dernier: number | null = null;
    let actif = true;
    const t = setInterval(async () => {
      try {
        const r = await fetch(base(pc) + '/api/studio/declencheur', { headers: entetes(operateur) });
        const d = await r.json();
        if (!actif) return;
        if (dernier !== null && d.n > dernier) prendre();
        dernier = d.n;
      } catch {
        // PC injoignable un instant : on réessaie
      }
    }, 600);
    return () => { actif = false; clearInterval(t); };
  }, [pc.adresse]);

  if (!permission) return <View style={s.page} />;
  if (!permission.granted) {
    return (
      <View style={[s.page, s.centre]}>
        <Text style={s.titre}>Appareil photo</Text>
        <Text style={s.doux}>Le Studio a besoin de l’appareil photo.</Text>
        <Pressable style={s.primaire} onPress={demander}><Text style={s.primaireTexte}>Autoriser</Text></Pressable>
      </View>
    );
  }
  return (
    <View style={s.page}>
      <View style={s.camera}>
        <CameraView ref={camera} style={StyleSheet.absoluteFill} facing="back" autofocus="on" />
        {flash && <View style={[StyleSheet.absoluteFill, { backgroundColor: '#fff', opacity: 0.7 }]} />}
        <View style={s.bandeau}>
          <Text style={s.pieceTexte}>{piece ? `${piece.code} · ${piece.photos} photo(s)` : 'Étiquette d’abord'}</Text>
          {piece ? <Text style={s.doux} numberOfLines={1}>{piece.nom}</Text> : null}
        </View>
      </View>
      <Text style={[s.message, erreur && { color: c.danger }]}>{message}</Text>
      <View style={s.actions}>
        <Pressable style={s.secondaire} onPress={() => { setPiece(null); setErreur(false); setMessage('Photographiez l’étiquette de la pièce suivante.'); }}>
          <Text style={s.secondaireTexte}>Pièce suivante</Text>
        </Pressable>
        <Pressable style={[s.declencheur, occupe && { opacity: 0.6 }]} onPress={prendre} disabled={occupe}>
          {occupe ? <ActivityIndicator color="#fff" /> : <View style={s.rond} />}
        </Pressable>
        <View style={{ flex: 1 }} />
      </View>
      <Text style={[s.doux, { textAlign: 'center', paddingBottom: 12 }]}>Astuce : Espace ou la pédale sur le PC prend aussi la photo.</Text>
    </View>
  );
}

const s = StyleSheet.create({
  page: { flex: 1, backgroundColor: c.fond },
  centre: { alignItems: 'center', justifyContent: 'center', padding: 24, gap: 12 },
  titre: { color: c.texte, fontSize: 22, fontWeight: '700' },
  doux: { color: c.doux, fontSize: 13 },
  camera: { flex: 1, margin: 10, borderRadius: rayon, overflow: 'hidden', backgroundColor: '#000' },
  bandeau: { position: 'absolute', left: 10, right: 10, top: 10, backgroundColor: 'rgba(10,18,38,.75)', borderRadius: 12, padding: 10 },
  pieceTexte: { color: c.texte, fontWeight: '700', fontSize: 16 },
  message: { color: c.texte, paddingHorizontal: 16, fontSize: 14, minHeight: 36 },
  actions: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 10 },
  secondaire: { flex: 1, borderWidth: 1, borderColor: c.bord, paddingVertical: 12, borderRadius: 12, alignItems: 'center' },
  secondaireTexte: { color: c.texte, fontWeight: '600' },
  declencheur: { width: 78, height: 78, borderRadius: 39, borderWidth: 4, borderColor: c.glacier, alignItems: 'center', justifyContent: 'center', marginHorizontal: 18 },
  rond: { width: 60, height: 60, borderRadius: 30, backgroundColor: '#fff' },
  primaire: { backgroundColor: c.accent, paddingHorizontal: 22, paddingVertical: 12, borderRadius: 12 },
  primaireTexte: { color: '#fff', fontWeight: '700' },
});
