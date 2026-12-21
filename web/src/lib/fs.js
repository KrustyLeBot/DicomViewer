// Local file access. Chrome/Edge use the File System Access API (read + delete);
// other browsers fall back to <input webkitdirectory> / drag-and-drop entries (read only).

export const canPickDirectory = typeof window !== 'undefined' && 'showDirectoryPicker' in window;

/** entry: { path, name, handle?, parent?, file?, root? } */
async function walkHandle(dir, prefix, root, out) {
  for await (const [name, h] of dir.entries()) {
    if (name.startsWith('.')) continue;
    const path = prefix ? `${prefix}/${name}` : name;
    if (h.kind === 'directory') await walkHandle(h, path, root, out);
    else out.push({ path, name, handle: h, parent: dir, root });
  }
}

export async function pickDirectory() {
  const dir = await window.showDirectoryPicker({ id: 'dicomviewer', mode: 'read' });
  const entries = [];
  await walkHandle(dir, dir.name, dir, entries);
  return { label: dir.name, roots: [dir], entries };
}

export async function rewalk(roots) {
  const entries = [];
  for (const r of roots) {
    if (r.kind === 'directory') await walkHandle(r, r.name, r, entries);
    else entries.push({ path: r.name, name: r.name, handle: r, root: r });
  }
  return entries;
}

export function fromFileList(files) {
  const entries = [...files].map((f) => {
    const path = f.webkitRelativePath || f.name;
    return { path, name: f.name, file: f };
  });
  const label = entries[0]?.path.split('/')[0] || 'Files';
  return { label, roots: [], entries };
}

function readEntries(reader) {
  return new Promise((resolve, reject) => reader.readEntries(resolve, reject));
}

async function walkEntry(entry, prefix, out) {
  const path = prefix ? `${prefix}/${entry.name}` : entry.name;
  if (entry.isFile) {
    const file = await new Promise((res, rej) => entry.file(res, rej));
    out.push({ path, name: entry.name, file });
  } else if (entry.isDirectory) {
    const reader = entry.createReader();
    for (;;) {
      const batch = await readEntries(reader);
      if (!batch.length) break;
      for (const e of batch) if (!e.name.startsWith('.')) await walkEntry(e, path, out);
    }
  }
}

/** Drag and drop. Must be called synchronously from the drop handler. */
export function fromDrop(dataTransfer) {
  const items = [...dataTransfer.items].filter((i) => i.kind === 'file');
  // Handles and entries must be requested before the first await, while the event is live.
  const handles = items.map((i) => (i.getAsFileSystemHandle ? i.getAsFileSystemHandle() : null));
  const legacy = items.map((i) => (i.webkitGetAsEntry ? i.webkitGetAsEntry() : null));
  return (async () => {
    const entries = [];
    const roots = [];
    if (handles.length && handles.every(Boolean)) {
      for (const hp of handles) {
        const h = await hp;
        if (!h) continue;
        roots.push(h);
        if (h.kind === 'directory') await walkHandle(h, h.name, h, entries);
        else entries.push({ path: h.name, name: h.name, handle: h, root: h });
      }
    } else {
      for (const e of legacy) if (e) await walkEntry(e, '', entries);
    }
    const label = roots[0]?.name || entries[0]?.path.split('/')[0] || 'Dropped files';
    return { label, roots, entries };
  })();
}

/** Demo case shipped with the site (public/demo, listed in manifest.json). Read only, kept in memory. */
export async function fromDemo(base = import.meta.env.BASE_URL) {
  const res = await fetch(`${base}demo/manifest.json`, { cache: 'no-cache' });
  if (!res.ok) throw new Error('The demo case is not available on this server');
  const manifest = await res.json();
  const entries = await Promise.all(manifest.files.map(async (p) => {
    const r = await fetch(`${base}demo/${p.split('/').map(encodeURIComponent).join('/')}`);
    if (!r.ok) throw new Error(`Demo file missing: ${p}`);
    const name = p.split('/').pop();
    return { path: `demo/${p}`, name, file: new File([await r.blob()], name, { type: 'application/dicom' }) };
  }));
  return { label: manifest.label, roots: [], entries };
}

export async function getFile(entry) {
  return entry.file || entry.handle.getFile();
}

export const canDelete = (entry) => !!(entry && entry.handle && (entry.parent || entry.handle.remove));

/** Asks for write access once per root; must run inside a user gesture. */
export async function ensureWritable(entries) {
  const roots = new Set(entries.map((e) => e.root || e.handle).filter(Boolean));
  for (const r of roots) {
    const opts = { mode: 'readwrite' };
    if ((await r.queryPermission?.(opts)) === 'granted') continue;
    if ((await r.requestPermission?.(opts)) !== 'granted') throw new Error('Write permission was denied');
  }
}

export async function deleteEntry(entry) {
  if (entry.parent) await entry.parent.removeEntry(entry.name);
  else if (entry.handle?.remove) await entry.handle.remove();
  else throw new Error('Deleting files needs Chrome or Edge');
}

export function downloadFile(file, name) {
  const url = URL.createObjectURL(file);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
