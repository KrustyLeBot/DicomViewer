<script>
  import { formatTag, humanName, tagInfo } from '../lib/dicom.js';
  import { LOCKED, isEditable } from '../lib/edit.js';

  // editable: the file can be changed; onedit(row) / ondelete(row) / onadd() open the editor.
  let { parsed, editable = false, onedit = () => {}, ondelete = () => {}, onadd = () => {} } = $props();
  let filter = $state('');
  let expanded = $state(new Set());
  let scrollTop = $state(0);
  let height = $state(400);
  const ROW = 24;
  const MAX_VALUE = 240;

  function valueText(el) {
    if (el.tag === '7FE00010') {
      return el.encapsulated ? `<encapsulated, ${el.encapsulated.fragments.length} fragment(s)>` : `<pixel data, ${el.len.toLocaleString()} bytes>`;
    }
    if (el.value == null) return el.len ? `<binary, ${el.len.toLocaleString()} bytes>` : '';
    let s = Array.isArray(el.value) ? el.value.join('\\') : String(el.value);
    if (el.vr === 'PN') s = s.replace(/\^/g, ' ');
    s = s.replace(/[\r\n]+/g, ' ');
    return s.length > MAX_VALUE ? `${s.slice(0, MAX_VALUE)} …` : s;
  }

  function rawText(el) {
    if (el.value == null) return '';
    return Array.isArray(el.value) ? el.value.join('\\') : String(el.value);
  }

  /** Flat list of every element, sequences expanded into items. */
  const all = $derived.by(() => {
    const out = [];
    if (!parsed) return out;
    const walk = (ds, depth, pid, prefix) => {
      for (const el of ds.elements.values()) {
        const info = tagInfo(el.tag);
        const priv = parseInt(el.tag.slice(0, 4), 16) % 2 === 1;
        const name = info ? humanName(info[1]) : priv ? 'Private tag' : 'Unknown';
        const id = `${pid}/${el.tag}`;
        const path = [...prefix, el.tag];
        const base = { id, pid, depth, tag: formatTag(el.tag), tagHex: el.tag, name, path };
        if (el.items) {
          out.push({ ...base, vr: 'SQ', value: `${el.items.length} item(s)`, kids: el.items.length > 0, seq: true, canDelete: true });
          el.items.forEach((it, i) => {
            const iid = `${id}#${i}`;
            out.push({ id: iid, pid: id, depth: depth + 1, tag: '', name: `Item ${i + 1}`, vr: '', value: `${it.elements.size} element(s)`, kids: it.elements.size > 0 });
            walk(it, depth + 2, iid, [...path, i]);
          });
        } else {
          out.push({ ...base, vr: el.vr, value: valueText(el), raw: rawText(el), kids: false,
            canEdit: isEditable(el.tag, el.vr), canDelete: !LOCKED.has(el.tag) });
        }
      }
    };
    walk(parsed.meta, 0, '', ['meta']);
    walk(parsed.ds, 0, '', []);
    return out;
  });

  const rows = $derived.by(() => {
    const q = filter.trim().toLowerCase();
    const byId = new Map(all.map((r) => [r.id, r]));
    if (q) {
      const keep = new Set();
      for (const r of all) {
        if (`${r.tag} ${r.name} ${r.value}`.toLowerCase().includes(q)) {
          let cur = r;
          while (cur && !keep.has(cur.id)) {
            keep.add(cur.id);
            cur = byId.get(cur.pid);
          }
        }
      }
      return all.filter((r) => keep.has(r.id));
    }
    return all.filter((r) => {
      let p = r.pid;
      while (p) {
        if (!expanded.has(p)) return false;
        p = byId.get(p)?.pid;
      }
      return true;
    });
  });

  const start = $derived(Math.max(0, Math.floor(scrollTop / ROW) - 10));
  const end = $derived(Math.min(rows.length, Math.ceil((scrollTop + height) / ROW) + 10));

  function toggle(r) {
    if (!r.kids || filter) return;
    const next = new Set(expanded);
    if (next.has(r.id)) next.delete(r.id);
    else next.add(r.id);
    expanded = next;
  }

  function copy(r) {
    navigator.clipboard?.writeText(`${r.tag}\t${r.name}\t${r.vr}\t${r.value}`);
  }
</script>

<div class="tags">
  <div class="top">
    <input type="search" placeholder="Filter tags (name, tag, value)…" bind:value={filter} />
    <button disabled={!editable} onclick={() => onadd()} title={editable ? 'Add a tag to this file' : 'Open a file to edit its tags'}>Add tag</button>
  </div>
  <div class="head"><span>Tag</span><span>Name</span><span>VR</span><span>Value</span></div>
  <div class="body" bind:clientHeight={height} onscroll={(e) => (scrollTop = e.currentTarget.scrollTop)}>
    <div style:height={`${rows.length * ROW}px`} style:position="relative">
      {#each rows.slice(start, end) as r, i (r.id)}
        <div
          class="row"
          class:seq={r.seq}
          style:top={`${(start + i) * ROW}px`}
          onclick={() => toggle(r)}
          ondblclick={() => (editable && r.canEdit ? onedit(r) : copy(r))}
          onkeydown={() => {}}
          role="row"
          tabindex="-1"
          title={r.value}
        >
          <span class="tag">{r.tag}</span>
          <span class="name" style:padding-left={`${r.depth * 12}px`}>
            {#if r.kids}<i class="chev" class:open={filter || expanded.has(r.id)}></i>{/if}{r.name}
          </span>
          <span class="vr">{r.vr}</span>
          <span class="value">{r.value}</span>
          {#if editable && (r.canEdit || r.canDelete)}
            <span class="acts">
              {#if r.canEdit}
                <button class="icon" title="Edit value" aria-label="Edit value" onclick={(e) => { e.stopPropagation(); onedit(r); }}>
                  <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M11 2.5l2.5 2.5L6 12.5H3.5V10z" /></svg>
                </button>
              {/if}
              {#if r.canDelete}
                <button class="icon del" title="Delete tag" aria-label="Delete tag" onclick={(e) => { e.stopPropagation(); ondelete(r); }}>
                  <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.7 8.5h5.6l.7-8.5" /></svg>
                </button>
              {/if}
            </span>
          {/if}
        </div>
      {/each}
    </div>
  </div>
</div>

<style>
  .tags {
    display: flex;
    flex-direction: column;
    min-height: 0;
    flex: 1;
    padding: 0 10px 8px;
  }

  .top {
    display: flex;
    gap: 6px;
  }

  .acts {
    position: absolute;
    right: 4px;
    top: 2px;
    display: none;
    gap: 2px;
    background: var(--card-hover);
    border-radius: 5px;
    overflow: visible !important;
  }

  .row:hover .acts {
    display: flex;
  }

  .icon {
    padding: 2px 5px;
    border: none;
    background: transparent;
    color: var(--sub);
    line-height: 0;
  }

  .icon:hover {
    color: var(--text);
  }

  .icon.del:hover {
    color: var(--danger);
    background: #3a1d24;
  }

  .head,
  .row {
    display: grid;
    grid-template-columns: 92px minmax(120px, 1.1fr) 30px 1fr;
    gap: 8px;
    align-items: center;
  }

  .head {
    color: var(--sub);
    font-weight: 600;
    font-size: 12px;
    padding: 8px 6px 6px;
    border-bottom: 1px solid var(--border);
  }

  .body {
    flex: 1;
    overflow: auto;
    min-height: 0;
  }

  .row {
    position: absolute;
    left: 0;
    right: 0;
    height: 24px;
    padding: 0 6px;
    font-size: 12px;
    border-radius: 5px;
    cursor: default;
  }

  .row:hover {
    background: var(--card-hover);
  }

  .row span {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .tag {
    font-family: Consolas, monospace;
    color: var(--sub);
    font-size: 11.5px;
  }

  .vr {
    color: var(--dim);
  }

  .seq .name {
    color: var(--link);
  }

  .chev {
    display: inline-block;
    width: 6px;
    height: 6px;
    border-right: 1.5px solid currentColor;
    border-bottom: 1.5px solid currentColor;
    transform: rotate(-45deg);
    margin: 0 6px 1px 0;
    transition: transform 0.12s;
  }

  .chev.open {
    transform: rotate(45deg);
  }
</style>
