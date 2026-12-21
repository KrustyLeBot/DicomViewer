<script>
  import { fileName, isSr, title } from '../lib/index.js';
  import { fmtDate } from '../lib/app.svelte.js';
  import { modalityColor } from '../lib/theme.js';

  let { app } = $props();

  // Row geometry, shared by the thumbnails and the connectors so they always line up.
  const PAD = 6; // row padding-left
  const THUMB = 54;
  const STEP = 36; // indent per depth level
  /** x (relative to the row's padding box) of the thumbnail centre at a depth. */
  const cx = (d) => PAD + d * STEP + THUMB / 2;

  const studies = $derived.by(() => {
    app.rev;
    return app.index.rows();
  });
  let collapsed = $state(new Set());
  let listEl;

  function toggle(uid) {
    const next = new Set(collapsed);
    if (next.has(uid)) next.delete(uid);
    else next.add(uid);
    collapsed = next;
  }

  function click(e, sop) {
    app.select(sop, { additive: e.ctrlKey || e.metaKey, range: e.shiftKey });
  }

  function details(r) {
    const parts = [];
    if (r.instanceNumber) parts.push(`#${r.instanceNumber}`);
    if (r.hasPixels && r.cols) parts.push(`${r.cols}×${r.rows}`);
    if (r.frames > 1) parts.push(`${r.frames} frames`);
    if (isSr(r)) parts.push('Structured report');
    const p = app.index.parent.get(r.sop);
    if (p) {
      const pr = app.record(p);
      parts.push(`→ ${pr.modality} ${fileName(pr)}`);
    }
    return parts.join('  ·  ');
  }

  $effect(() => {
    const sop = app.cur;
    if (!sop || !listEl) return;
    const el = listEl.querySelector(`[data-sop="${CSS.escape(sop)}"]`);
    el?.scrollIntoView({ block: 'nearest' });
  });
</script>

<div class="tree" bind:this={listEl}>
  {#each studies as st (st.uid)}
    {@const r0 = st.first}
    <button class="study" onclick={() => toggle(st.uid)} title={st.uid}>
      <span class="chev" class:open={!collapsed.has(st.uid)}></span>
      <span class="study-text">
        <span class="study-title">{r0.patientName || r0.patientId || 'Unknown patient'}</span>
        <span class="study-sub">{[fmtDate(r0.studyDate), r0.studyDesc || r0.accession].filter(Boolean).join(' · ') || st.uid}</span>
      </span>
      <span class="count">{st.count}</span>
    </button>
    {#if !collapsed.has(st.uid)}
      {#each st.rows as row (row.sop)}
        {@const r = app.record(row.sop)}
        {@const links = app.index.linkCount(row.sop)}
        {@const thumb = app.thumbs.get(row.sop)}
        <div
          class="row"
          class:selected={app.selected.has(row.sop)}
          class:current={app.cur === row.sop}
          class:linked={app.highlight.has(row.sop) && !app.selected.has(row.sop)}
          data-sop={row.sop}
          role="option"
          aria-selected={app.selected.has(row.sop)}
          tabindex="-1"
          onclick={(e) => click(e, row.sop)}
          onkeydown={() => {}}
          title={`${r.sopClass}\n${r.path}`}
        >
          <!-- A connector hangs from the parent's thumbnail centre down to this row's thumbnail. -->
          {#each row.guides as cont, i}
            {#if i >= 1 && i <= row.depth - 1 && cont}<span class="vline" style:left={`${cx(i - 1)}px`}></span>{/if}
          {/each}
          {#if row.depth > 0}
            <span class="elbow" class:last={row.last} style:left={`${cx(row.depth - 1)}px`}
              style:width={`${PAD + row.depth * STEP - cx(row.depth - 1)}px`}></span>
          {/if}
          <div class="thumb" style:margin-left={`${row.depth * STEP}px`}>
            {#if thumb}
              <img src={thumb} alt="" draggable="false" />
            {:else if isSr(r)}
              <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke={modalityColor(r.modality)} stroke-width="1.5">
                <path d="M6 3h8l4 4v14H6z" fill={modalityColor(r.modality) + '22'} /><path d="M9 11h6M9 14h6M9 17h4" />
              </svg>
            {:else}
              <span class="ph">{r.hasPixels ? '' : r.modality}</span>
            {/if}
            {#if row.hasChildren}<span class="kids-line"></span>{/if}
          </div>
          <div class="meta">
            <div class="line1">
              <span class="badge" style:color={modalityColor(r.modality)} style:background={modalityColor(r.modality) + '2e'}>{r.modality}</span>
              <span class="title">{title(r)}</span>
              {#if links}
                <span class="links" title={`${links} linked object${links > 1 ? 's' : ''}`}>
                  <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
                    <path d="M6.5 9.5l3-3M7 4.5l1-1a2.8 2.8 0 014 4l-1 1M9 11.5l-1 1a2.8 2.8 0 01-4-4l1-1" />
                  </svg>{links}
                </span>
              {/if}
            </div>
            <div class="line2">{details(r)}</div>
            <div class="line3">{fileName(r)}</div>
          </div>
        </div>
      {/each}
    {/if}
  {/each}
</div>

<style>
  .tree {
    overflow-y: auto;
    padding: 0 6px 8px 8px;
    flex: 1;
    min-height: 0;
  }

  .study {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 8px;
    text-align: left;
    padding: 9px 10px;
    margin: 4px 0 4px;
    border-radius: 9px;
    border: none;
    background: var(--card);
  }

  .chev {
    width: 8px;
    height: 8px;
    border-right: 1.6px solid var(--sub);
    border-bottom: 1.6px solid var(--sub);
    transform: rotate(-45deg);
    transition: transform 0.15s;
    flex: none;
    margin: 0 2px;
  }

  .chev.open {
    transform: rotate(45deg);
  }

  .study-text {
    display: flex;
    flex-direction: column;
    min-width: 0;
    flex: 1;
  }

  .study-title {
    font-weight: 600;
    font-size: 13.5px;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .study-sub {
    color: var(--sub);
    font-size: 11.5px;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .count {
    background: var(--select);
    color: #b9c8ff;
    border-radius: 9px;
    padding: 0 8px;
    font-size: 11.5px;
    line-height: 18px;
  }

  .row {
    position: relative;
    display: flex;
    align-items: center;
    gap: 10px;
    height: 64px;
    padding: 4px 8px 4px 6px;
    margin: 2px 0;
    border-radius: 9px;
    border: 1px solid transparent;
    cursor: pointer;
    user-select: none;
    outline: none;
  }

  .row:hover {
    background: var(--card-hover);
  }

  .row.linked {
    background: rgba(91, 140, 255, 0.1);
  }

  .row.selected {
    background: var(--select);
  }

  .row.current {
    border-color: var(--accent);
  }

  /* Connectors: the rows are 2px apart and have a 1px border, so lines overhang by 3px to join. */
  .vline,
  .elbow {
    position: absolute;
    top: -4px;
    bottom: -4px;
    margin-left: -1px;
    border-left: 2px solid rgba(122, 162, 255, 0.5);
    pointer-events: none;
  }

  .elbow::after {
    content: '';
    position: absolute;
    left: -2px;
    top: 0;
    height: calc(50% + 4px);
    width: 100%;
    border-left: 2px solid rgba(122, 162, 255, 0.5);
    border-bottom: 2px solid rgba(122, 162, 255, 0.5);
    border-bottom-left-radius: 8px;
  }

  .elbow.last {
    border-left-color: transparent;
  }

  .thumb {
    position: relative;
    width: 54px;
    height: 54px;
    flex: none;
    border-radius: 7px;
    background: #07080a;
    box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.07);
    display: grid;
    place-items: center;
  }

  /* Absolute so a tall image (long report, spine) is cropped to the box instead of stretching the row. */
  .thumb img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
    border-radius: 7px;
  }

  .kids-line {
    position: absolute;
    left: 50%;
    top: 100%;
    height: 10px;
    margin-left: -1px;
    border-left: 2px solid rgba(122, 162, 255, 0.5);
  }

  .ph {
    color: var(--dim);
    font-size: 10px;
    font-weight: 700;
  }

  .meta {
    min-width: 0;
    flex: 1;
  }

  .line1 {
    display: flex;
    align-items: center;
    gap: 7px;
    min-width: 0;
  }

  .title {
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    flex: 1;
    min-width: 0;
  }

  .links {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    color: var(--link);
    background: rgba(122, 162, 255, 0.15);
    border-radius: 9px;
    padding: 0 7px;
    font-size: 11px;
    line-height: 17px;
    flex: none;
  }

  .line2,
  .line3 {
    font-size: 11.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .line2 {
    color: var(--sub);
    margin-top: 3px;
  }

  .line3 {
    color: var(--dim);
  }
</style>
