// The fields somebody doesn't want from fetched metadata, remembered in this browser.
// What was unticked is kept, not what was ticked: a field a later result adds starts ticked.
const KEY = 'cwng-fetch-fields-off';

export function fieldsLeftOut(): Set<string> {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(KEY) ?? '[]');
    return new Set(Array.isArray(kept) ? kept.filter((k) => typeof k === 'string') : []);
  } catch { return new Set(); }
}

export function rememberFields(names: string[], on: boolean) {
  const out = fieldsLeftOut();
  for (const name of names) if (on) out.delete(name); else out.add(name);
  try { localStorage.setItem(KEY, JSON.stringify([...out])); } catch { /* storage is blocked */ }
}
