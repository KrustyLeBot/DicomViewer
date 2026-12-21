<script>
  import Self from './SrItems.svelte';
  import SrRef from './SrRef.svelte';

  let { items, depth = 0, app } = $props();

  const code = (seq) => (seq && seq[0] ? seq[0].str('CodeMeaning') || seq[0].str('CodeValue') : '');
  const da = (v) => (/^\d{8}/.test(v) ? `${v.slice(0, 4)}-${v.slice(4, 6)}-${v.slice(6, 8)}` : v);
  const tm = (v) => {
    v = (v || '').split('.')[0];
    return /^\d{6}$/.test(v) ? `${v.slice(0, 2)}:${v.slice(2, 4)}:${v.slice(4, 6)}` : v;
  };

  /** Groups consecutive leaf items into tables, containers and long texts break the flow. */
  const blocks = $derived.by(() => {
    const out = [];
    let rows = null;
    for (const it of items) {
      const vt = it.str('ValueType');
      const name = code(it.seq('ConceptNameCodeSequence')) || vt;
      const relRaw = it.str('RelationshipType');
      const rel = relRaw && relRaw !== 'CONTAINS' ? relRaw.replace(/_/g, ' ').toLowerCase() : '';
      const children = it.seq('ContentSequence');
      if (vt === 'CONTAINER') {
        rows = null;
        out.push({ type: 'container', name, children });
        continue;
      }
      const text = it.str('TextValue');
      if (vt === 'TEXT' && text.length > 70) {
        rows = null;
        out.push({ type: 'longtext', name, text });
      } else {
        if (!rows) {
          rows = { type: 'rows', rows: [] };
          out.push(rows);
        }
        rows.rows.push({ name, rel, it, vt });
      }
      if (children.length) {
        rows = null;
        out.push({ type: 'nested', children });
      }
    }
    return out;
  });

  function num(it) {
    const m = it.seq('MeasuredValueSequence')[0];
    if (!m) return { v: 'no value', u: '' };
    let u = code(m.seq('MeasurementUnitsCodeSequence'));
    if (['1', 'no units', '{ratio}'].includes(u)) u = '';
    return { v: m.str('NumericValue'), u };
  }
</script>

{#each blocks as b}
  {#if b.type === 'container'}
    <h3 style:font-size={`${Math.max(13, 17 - depth * 1.5)}px`}>{b.name}</h3>
    <Self items={b.children} depth={depth + 1} {app} />
  {:else if b.type === 'longtext'}
    <div class="lt-name">{b.name}</div>
    <div class="longtext">{b.text}</div>
  {:else if b.type === 'nested'}
    <div class="nested"><Self items={b.children} depth={depth + 1} {app} /></div>
  {:else}
    <div class="table">
      {#each b.rows as r}
        <div class="k">{r.name}{#if r.rel}<small>{r.rel}</small>{/if}</div>
        <div class="v">
          {#if r.vt === 'TEXT'}{r.it.str('TextValue')}
          {:else if r.vt === 'NUM'}{@const n = num(r.it)}<b>{n.v}</b> <span class="u">{n.u}</span>
          {:else if r.vt === 'CODE'}{code(r.it.seq('ConceptCodeSequence'))}
          {:else if r.vt === 'DATE'}{da(r.it.str('Date'))}
          {:else if r.vt === 'TIME'}{tm(r.it.str('Time'))}
          {:else if r.vt === 'DATETIME'}{da(r.it.str('DateTime'))} {tm(r.it.str('DateTime').slice(8))}
          {:else if r.vt === 'PNAME'}{r.it.all('PersonName').replace(/\^/g, ' ')}
          {:else if r.vt === 'UIDREF'}<code>{r.it.str('UID')}</code>
          {:else if ['IMAGE', 'COMPOSITE', 'WAVEFORM'].includes(r.vt)}
            {#each r.it.seq('ReferencedSOPSequence') as ref}<SrRef uid={ref.str('ReferencedSOPInstanceUID')} {app} />{/each}
          {:else if r.vt === 'SCOORD' || r.vt === 'SCOORD3D'}
            {r.it.str('GraphicType')} ({Math.floor(r.it.values('GraphicData').length / (r.vt === 'SCOORD3D' ? 3 : 2))} points)
          {:else}<span class="u">{r.vt}</span>{/if}
        </div>
      {/each}
    </div>
  {/if}
{/each}

<style>
  h3 {
    margin: 18px 0 6px;
    font-weight: 600;
  }

  .table {
    display: grid;
    grid-template-columns: minmax(160px, 38%) 1fr;
    border-radius: 8px;
    overflow: hidden;
    margin: 4px 0 10px;
    border: 1px solid var(--border);
  }

  .k,
  .v {
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
  }

  .table > :nth-last-child(-n + 2) {
    border-bottom: none;
  }

  .k {
    color: var(--sub);
    background: var(--card);
  }

  .k small {
    display: block;
    color: var(--dim);
    font-size: 10.5px;
  }

  .v {
    background: #171b22;
    word-break: break-word;
  }

  .u {
    color: var(--sub);
  }

  code {
    font-family: Consolas, monospace;
    font-size: 12px;
  }

  .lt-name {
    color: var(--sub);
    margin: 12px 0 4px;
  }

  .longtext {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px 14px;
    line-height: 1.6;
    white-space: pre-wrap;
    margin-bottom: 10px;
  }

  .nested {
    margin-left: 18px;
    padding-left: 12px;
    border-left: 2px solid var(--border);
  }
</style>
