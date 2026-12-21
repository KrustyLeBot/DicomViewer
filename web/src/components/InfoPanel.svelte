<script>
  import { fileName, sopClassName, title, transferSyntaxName } from '../lib/index.js';
  import { humanSize } from '../lib/app.svelte.js';
  import { modalityColor } from '../lib/theme.js';

  let { app } = $props();
  const rec = $derived.by(() => {
    app.rev;
    return app.cur ? app.record(app.cur) : null;
  });

  const links = $derived.by(() => {
    app.rev;
    if (!rec) return [];
    const out = [];
    const seen = new Set();
    for (const ref of rec.refs) {
      if (seen.has(`r${ref}`)) continue;
      seen.add(`r${ref}`);
      out.push({ sop: ref, r: app.record(ref), rel: 'references' });
    }
    for (const s of app.index.referencedBy.get(rec.sop) || []) {
      if (seen.has(`b${s}`)) continue;
      seen.add(`b${s}`);
      out.push({ sop: s, r: app.record(s), rel: 'referenced by' });
    }
    return out;
  });

  const deletable = $derived(rec ? app.canDelete(rec.sop) : false);
</script>

{#if rec}
  <div class="info">
    <div class="title">{title(rec)}</div>
    <div class="sub">{rec.plain ? 'Image file, not DICOM' : sopClassName(rec.sopClass)}</div>
    <div class="grid">
      <span>Modality</span><span>{rec.modality}</span>
      <span>Instance</span><span>{rec.instanceNumber || '—'}</span>
      <span>Dimensions</span><span>{rec.hasPixels ? `${rec.cols} × ${rec.rows}${rec.frames > 1 ? `  ·  ${rec.frames} frames` : ''}` : '—'}</span>
      {#if !rec.plain}<span>Transfer syntax</span><span>{transferSyntaxName(rec.transferSyntax)}</span>{/if}
      <span>File</span><span title={rec.path}>{fileName(rec)}  ·  {humanSize(rec.size || 0)}</span>
      {#if !rec.plain}<span>SOP Instance</span><span class="uid">{rec.sop}</span>{/if}
    </div>
    <div class="actions">
      <button onclick={() => app.download(rec.sop)}>Download file</button>
      <button
        class="danger"
        disabled={!deletable}
        title={deletable ? 'Delete this file from disk' : 'Deleting files needs Chrome or Edge, with the folder opened through "Open folder" or drag and drop'}
        onclick={() => app.askDelete()}>Delete instance</button>
    </div>
  </div>
  <div class="panel-title">Linked objects · {links.length || 'none'}</div>
  {#if links.length}
    <div class="links">
      {#each links as l}
        {#if l.r}
          <button class="link" onclick={() => app.select(l.sop)}>
            {#if app.thumbs.get(l.sop)}
              <img src={app.thumbs.get(l.sop)} alt="" />
            {:else}
              <span class="ph" style:background={modalityColor(l.r.modality) + '33'}></span>
            {/if}
            <span class="lt">
              <span>{l.rel === 'references' ? '→' : '←'} <b style:color={modalityColor(l.r.modality)}>{l.r.modality}</b> · {title(l.r)}</span>
              <small>This {rec.modality} {l.rel} it · {fileName(l.r)}</small>
            </span>
          </button>
        {:else}
          <div class="link missing">
            <span class="ph"></span>
            <span class="lt"><span>Not in folder</span><small>{l.sop}</small></span>
          </div>
        {/if}
      {/each}
    </div>
  {/if}
{:else}
  <div class="info"><div class="title">No selection</div></div>
{/if}

<style>
  .info {
    padding: 4px 12px 8px;
  }

  .title {
    font-size: 16px;
    font-weight: 600;
  }

  .sub {
    color: var(--sub);
    margin-bottom: 8px;
  }

  .grid {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 3px 14px;
  }

  .grid > :nth-child(odd) {
    color: var(--sub);
  }

  .grid > span {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .uid {
    white-space: normal !important;
    word-break: break-all;
    user-select: all;
  }

  .actions {
    display: flex;
    justify-content: space-between;
    margin-top: 10px;
  }

  .links {
    padding: 0 10px 10px;
    display: flex;
    flex-direction: column;
    gap: 4px;
    max-height: 250px;
    overflow-y: auto;
  }

  .link {
    display: flex;
    align-items: center;
    gap: 10px;
    text-align: left;
    padding: 6px 8px;
    border: none;
    background: var(--card);
  }

  .link img,
  .ph {
    width: 40px;
    height: 40px;
    object-fit: cover;
    border-radius: 6px;
    flex: none;
    background: #07080a;
  }

  .lt {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  .lt > * {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  small {
    color: var(--sub);
    font-size: 11.5px;
  }

  .missing {
    color: var(--dim);
  }
</style>
