// Trouver le PC du logiciel sur le Wi-Fi : on essaie l'adresse retenue, puis toutes les adresses du réseau.
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Network from 'expo-network';

export const PORT = 8765;
const CLE_PC = 'snowolf-pc';
const CLE_OPERATEUR = 'snowolf-operateur';

export type Pc = { adresse: string; version?: string; demo?: boolean };

export function base(pc: Pc): string {
  return `http://${pc.adresse}:${PORT}`;
}

async function essayer(adresse: string, delai = 1200): Promise<Pc | null> {
  const arret = new AbortController();
  const minuteur = setTimeout(() => arret.abort(), delai);
  try {
    const r = await fetch(`http://${adresse}:${PORT}/api/logiciel`, { signal: arret.signal });
    const d = await r.json();
    // « Stock Mac » est l'identifiant technique gardé pour la compatibilité ; « SNOWOLF » à l'avenir.
    if (d && (d.logiciel === 'Stock Mac' || d.logiciel === 'SNOWOLF')) {
      return { adresse, version: d.version, demo: !!d.demo };
    }
  } catch {
    // rien ici
  } finally {
    clearTimeout(minuteur);
  }
  return null;
}

export async function verifier(pc: Pc): Promise<boolean> {
  return (await essayer(pc.adresse, 2500)) !== null;
}

/** Cherche les PC SNOWOLF du réseau (environ 3 à 5 s). */
export async function chercher(progres?: (fait: number) => void): Promise<Pc[]> {
  const ip = await Network.getIpAddressAsync().catch(() => '');
  const m = /^(\d+\.\d+\.\d+)\.(\d+)$/.exec(ip || '');
  if (!m) return [];
  const prefixe = m[1];
  const adresses = Array.from({ length: 254 }, (_, i) => `${prefixe}.${i + 1}`).filter((a) => a !== ip);
  const trouves: Pc[] = [];
  let fait = 0;
  const parLot = 48;
  for (let i = 0; i < adresses.length; i += parLot) {
    const lot = await Promise.all(adresses.slice(i, i + parLot).map((a) => essayer(a)));
    lot.forEach((p) => p && trouves.push(p));
    fait += Math.min(parLot, adresses.length - i);
    progres?.(fait / adresses.length);
  }
  return trouves;
}

export async function pcRetenu(): Promise<Pc | null> {
  const t = await AsyncStorage.getItem(CLE_PC);
  return t ? (JSON.parse(t) as Pc) : null;
}
export async function retenirPc(pc: Pc | null): Promise<void> {
  if (pc) await AsyncStorage.setItem(CLE_PC, JSON.stringify(pc));
  else await AsyncStorage.removeItem(CLE_PC);
}
export async function operateur(): Promise<string> {
  return (await AsyncStorage.getItem(CLE_OPERATEUR)) || '';
}
export async function retenirOperateur(nom: string): Promise<void> {
  await AsyncStorage.setItem(CLE_OPERATEUR, nom.trim());
}

/** En-têtes des appels au logiciel : le nom de l'opérateur (comme le cookie du navigateur). */
export function entetes(nom: string, json = false): Record<string, string> {
  const h: Record<string, string> = { Accept: 'application/json', 'X-Requested-With': 'snowolf-appli' };
  const n = cookieNom(nom);
  if (n) h.Cookie = `operateur=${n}`;
  if (json) h['Content-Type'] = 'application/json';
  return h;
}

/** Nom utilisable dans un cookie (sans accents ni caractères spéciaux). */
export function cookieNom(nom: string): string {
  return nom.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^A-Za-z0-9 ._-]/g, '').trim().slice(0, 40);
}
