<script>
  import { sopClassName } from '../lib/index.js';
  import SrItems from './SrItems.svelte';
  import SrRef from './SrRef.svelte';

  let { app } = $props();
  const ds = $derived(app.header?.ds);
  const code = (seq) => (seq && seq[0] ? seq[0].str('CodeMeaning') || seq[0].str('CodeValue') : '');
  const da = (v) => (/^\d{8}/.test(v) ? `${v.slice(0, 4)}-${v.slice(4, 6)}-${v.slice(6, 8)}` : v);
  const tm = (v) => {
    v = (v || '').split('.')[0];
    return /^\d{6}$/.test(v) ? `${v.slice(0, 2)}:${v.slice(2, 4)}:${v.slice(4, 6)}` : v;
  };

  const evidence = $derived.by(() => {
    if (!ds) return [];
    const out = [];
    for (const k of ['CurrentRequestedProcedureEvidenceSequence', 'PertinentOtherEvidenceSequence']) {
      for (const e of ds.seq(k)) {
        for (const s of e.seq('ReferencedSOPSequence')) out.push(s.str('ReferencedSOPInstanceUID'));
        for (const ser of e.seq('ReferencedSeriesSequence')) for (const s of ser.seq('ReferencedSOPSequence')) out.push(s.str('ReferencedSOPInstanceUID'));
      }
    }
    return [...new Set(out.filter(Boolean))];
  });

  const meta = $derived(ds ? [
    ['Patient', ds.all('PatientName').replace(/\^/g, ' ')],
    ['Patient ID', ds.str('PatientID')],
    ['Study date', da(ds.str('StudyDate'))],
    ['Content', `${da(ds.str('ContentDate'))} ${tm(ds.str('ContentTime'))}`.trim()],
    ['Study', ds.str('StudyDescription')],
  ].filter(([, v]) => v) : []);

  const flag = (v, good) => ({ text: v.charAt(0) + v.slice(1).toLowerCase(), color: v === good ? '#2ecc8f' : '#ffb454' });
</script>

<div class="sr">
  {#if !ds}
    <div class="empty">{app.cur && app.record(app.cur) && !app.record(app.cur).hasPixels && !app.header ? 'Loading report…' : ''}</div>
  {:else if !ds.has('ContentSequence') && !ds.str('Modality').startsWith('SR')}
    <div class="empty">This instance has no pixel data.</div>
  {:else}
    <div class="kicker">Structured report · {sopClassName(ds.str('SOPClassUID'))}</div>
    <h1>{code(ds.seq('ConceptNameCodeSequence')) || ds.str('SeriesDescription') || 'Structured Report'}</h1>
    <div class="chips">
      {#if ds.str('CompletionFlag')}{@const f = flag(ds.str('CompletionFlag'), 'COMPLETE')}<span class="chip" style:color={f.color} style:background={f.color + '26'}>{f.text}</span>{/if}
      {#if ds.str('VerificationFlag')}{@const f = flag(ds.str('VerificationFlag'), 'VERIFIED')}<span class="chip" style:color={f.color} style:background={f.color + '26'}>{f.text}</span>{/if}
      {#if ds.str('Manufacturer')}<span class="chip" style:color="var(--link)" style:background="#7aa2ff26">{ds.str('Manufacturer')}</span>{/if}
    </div>
    <div class="meta">
      {#each meta as [k, v]}<div><small>{k}</small><span>{v}</span></div>{/each}
    </div>
    {#if evidence.length}
      <div class="section">Evidence</div>
      <div class="evidence">{#each evidence as uid}<SrRef {uid} {app} big />{/each}</div>
    {/if}
    <div class="section">Content</div>
    <SrItems items={ds.seq('ContentSequence')} {app} />
  {/if}
</div>

<style>
  .sr {
    flex: 1;
    overflow-y: auto;
    padding: 26px 34px 40px;
    min-height: 0;
  }

  .empty {
    color: var(--sub);
    padding: 40px 0;
    text-align: center;
  }

  .kicker,
  .section {
    color: var(--sub);
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 1px;
    text-transform: uppercase;
  }

  .section {
    margin: 22px 0 6px;
  }

  h1 {
    margin: 4px 0 8px;
    font-size: 24px;
    font-weight: 600;
  }

  .chips {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }

  .chip {
    font-size: 11px;
    font-weight: 600;
    padding: 2px 10px;
    border-radius: 10px;
  }

  .meta {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 28px;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 16px;
    margin-top: 16px;
  }

  .meta div {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  .meta small {
    color: var(--sub);
    font-size: 11px;
  }

  .meta span {
    word-break: break-word;
  }

  .evidence {
    display: flex;
    flex-wrap: wrap;
  }
</style>
