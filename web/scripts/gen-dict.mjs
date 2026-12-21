// Generates src/lib/dict.json (tag -> [VR, keyword]) from the dcmjs data dictionary.
// Run with `npm run gen-dict` after upgrading dcmjs; the output is committed.
import { writeFileSync } from 'node:fs';
import dcmjs from 'dcmjs';

const out = {};
for (const e of Object.values(dcmjs.data.DicomMetaDictionary.nameMap)) {
  const m = /^\(([0-9A-F]{4}),([0-9A-F]{4})\)$/i.exec(e.tag);
  if (!m) continue;
  out[(m[1] + m[2]).toUpperCase()] = [e.vr.split('|')[0].trim() || 'UN', e.name];
}
writeFileSync(new URL('../src/lib/dict.json', import.meta.url), JSON.stringify(out));
console.log(`wrote ${Object.keys(out).length} tags`);
