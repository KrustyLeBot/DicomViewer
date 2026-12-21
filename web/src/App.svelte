<script>
  import { onMount } from 'svelte';
  import InfoPanel from './components/InfoPanel.svelte';
  import SrView from './components/SrView.svelte';
  import TagEditor from './components/TagEditor.svelte';
  import TagTable from './components/TagTable.svelte';
  import Tree from './components/Tree.svelte';
  import Viewer from './components/Viewer.svelte';
  import { App, humanSize } from './lib/app.svelte.js';
  import { canPickDirectory, fromDemo, fromDrop, fromFileList, pickDirectory } from './lib/fs.js';
  import { fileName, title } from './lib/index.js';

  const app = new App();
  // Dev-only handle for automated browser checks.
  if (import.meta.env.DEV) window.__app = app;
  let dragging = $state(false);
  let folderInput;
  let fileInput;

  const hasData = $derived.by(() => {
    app.rev;
    return app.index.records.size > 0 || app.scanning;
  });
  const stats = $derived.by(() => {
    app.rev;
    return app.stats();
  });
  const imageMode = $derived(app.mode === 'image' || app.mode === 'seg');

  let demoLoading = $state(false);
  // Demo buttons only show when the server ships a demo case (public/demo/manifest.json).
  let demoAvailable = $state(false);

  async function openDemo() {
    demoLoading = true;
    try {
      await app.open(await fromDemo());
    } catch (e) {
      app.showToast(e.message || String(e));
    } finally {
      demoLoading = false;
    }
  }

  async function openFolder() {
    if (canPickDirectory) {
      try {
        await app.open(await pickDirectory());
      } catch (e) {
        if (e?.name !== 'AbortError') app.showToast(e.message || String(e));
      }
    } else {
      folderInput.click();
    }
  }

  function onInput(e) {
    if (e.currentTarget.files?.length) app.open(fromFileList(e.currentTarget.files));
    e.currentTarget.value = '';
  }

  function onDrop(e) {
    e.preventDefault();
    dragging = false;
    if (!e.dataTransfer?.items?.length) return;
    fromDrop(e.dataTransfer).then((r) => r.entries.length && app.open(r));
  }

  function onKey(e) {
    const t = e.target;
    if (t instanceof HTMLInputElement || t instanceof HTMLSelectElement || t instanceof HTMLTextAreaElement) return;
    if (app.confirm || app.tagEdit || app.tagDelete) {
      if (e.key === 'Escape') app.confirm = app.tagDelete = null;
      return;
    }
    const k = e.key;
    if ((e.ctrlKey || e.metaKey) && k.toLowerCase() === 'z') {
      e.preventDefault();
      app.undoEdit();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && k.toLowerCase() === 'o') {
      e.preventDefault();
      openFolder();
    } else if (k === 'ArrowDown' || k === 'ArrowUp') {
      e.preventDefault();
      app.step(k === 'ArrowDown' ? 1 : -1);
    } else if (k === 'PageDown' || k === 'ArrowRight') {
      e.preventDefault();
      app.setFrame(app.frame + 1);
    } else if (k === 'PageUp' || k === 'ArrowLeft') {
      e.preventDefault();
      app.setFrame(app.frame - 1);
    } else if (k === 'Delete') {
      app.askDelete();
    } else if (!e.ctrlKey && !e.metaKey && !e.altKey) {
      const map = {
        f: () => app.engine?.fit(),
        1: () => app.engine?.actualSize(),
        i: () => app.toggleInvert(),
        r: () => app.resetView(),
        o: () => app.toggleOverlay(),
      };
      map[k.toLowerCase()]?.();
    }
  }

  // The release build copies the desktop exe into the site; the button only shows when it is there.
  const desktopUrl = `${import.meta.env.BASE_URL}download/DicomViewer.exe`;
  let desktopSize = $state(0);

  onMount(() => {
    fetch(desktopUrl, { method: 'HEAD', cache: 'no-cache' })
      .then((r) => {
        const n = Number(r.headers.get('content-length') || 0);
        // A missing file falls back to index.html (text/html): not the exe.
        if (r.ok && !(r.headers.get('content-type') || '').includes('text/html') && n > 1e6) desktopSize = n;
      })
      .catch(() => {});
    fetch(`${import.meta.env.BASE_URL}demo/manifest.json`, { method: 'HEAD', cache: 'no-cache' })
      .then((r) => { demoAvailable = r.ok && (r.headers.get('content-type') || '').includes('json'); })
      .catch(() => {});
    const prevent = (e) => e.preventDefault();
    window.addEventListener('dragover', prevent);
    return () => window.removeEventListener('dragover', prevent);
  });
</script>

<svelte:window onkeydown={onKey} />

<input bind:this={folderInput} type="file" webkitdirectory multiple hidden onchange={onInput} />
<input bind:this={fileInput} type="file" multiple hidden onchange={onInput} />

<div
  class="shell"
  role="application"
  ondragenter={(e) => { e.preventDefault(); dragging = true; }}
  ondragleave={(e) => { if (!e.relatedTarget) dragging = false; }}
  ondrop={onDrop}
>
  <header class="toolbar">
    <div class="brand">
      <svg viewBox="0 0 32 32" width="22" height="22" aria-hidden="true">
        <rect x="1" y="1" width="30" height="30" rx="8" fill="#1c2436" />
        <rect x="10" y="6" width="12" height="5" rx="2" fill="#dfe7ff" />
        <rect x="9" y="13.5" width="14" height="5" rx="2" fill="#bcd0ff" />
        <rect x="8" y="21" width="16" height="5" rx="2" fill="#8fb0ff" />
        <rect x="7" y="12" width="18" height="8" rx="3" fill="none" stroke="#2ecc8f" stroke-width="1.6" />
      </svg>
      <span>DICOM Viewer</span>
    </div>
    {#if desktopSize}
      <a class="dl" href={desktopUrl} download="DicomViewer.exe"
        title={`Windows desktop app: a single DicomViewer.exe (${(desktopSize / 1e6).toFixed(0)} MB), no install needed`}>
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M8 2.5v7.5M4.8 7l3.2 3.2L11.2 7M3 12.8h10" />
        </svg>
        Desktop app
      </a>
    {/if}
    <button class="primary" onclick={openFolder} title="Open a folder (Ctrl+O)">Open folder</button>
    <button onclick={() => fileInput.click()} title="Open individual files">Open files</button>
    {#if demoAvailable}
      <button onclick={openDemo} disabled={demoLoading || app.scanning} title="Load the sample case from the server">{demoLoading ? 'Loading…' : 'Demo'}</button>
    {/if}
    <button onclick={() => app.reload()} disabled={!app.roots.length || app.scanning} title="Rescan the folder">Reload</button>
    <span class="sep"></span>
    <button disabled={!imageMode} onclick={() => app.engine?.fit()} title="Fit to view (F)">Fit</button>
    <button disabled={!imageMode} onclick={() => app.engine?.actualSize()} title="Actual pixels (1)">1:1</button>
    <button disabled={!imageMode} onclick={() => app.toggleInvert()} title="Invert (I)">Invert</button>
    <button disabled={!imageMode} onclick={() => app.resetView()} title="Reset window and zoom (R)">Reset</button>
    <select disabled={!imageMode || !app.isGray} value={app.wlIndex} onchange={(e) => app.applyPreset(+e.currentTarget.value)} title="Window presets. Right-drag on the image to adjust.">
      {#if app.isGray}
        {#each app.wlPresets as p, i}<option value={i} disabled={p.c == null}>{p.label}</option>{/each}
      {:else}
        <option>{imageMode ? 'Color image' : 'Window'}</option>
      {/if}
    </select>
    <span class="sep"></span>
    <button class:on={app.overlayAvailable && app.overlayOn} disabled={!app.overlayAvailable || !imageMode} onclick={() => app.toggleOverlay()} title="Show the linked segmentation on the image (O)">Segmentation</button>
    <label class="ctl" class:dis={!app.overlayAvailable || !imageMode}>
      Opacity
      <input type="range" min="5" max="100" value={Math.round(app.opacity * 100)} disabled={!app.overlayAvailable || !imageMode} oninput={(e) => app.setOpacity(e.currentTarget.value / 100)} />
    </label>
    <label class="ctl" class:dis={!app.overlayAvailable || !imageMode}>
      <input type="checkbox" checked={app.outline} disabled={!app.overlayAvailable || !imageMode} onchange={(e) => app.setOutline(e.currentTarget.checked)} /> Contour
    </label>
    <span class="grow"></span>
    <button
      disabled={!imageMode || app.exporting}
      onclick={() => app.exportPdf()}
      title={app.mode === 'sr' ? 'Reports cannot be exported: open the linked Secondary Capture, which is the printable report' : 'Export the image as shown (window, overlay) to an uncompressed PDF, one page per frame'}
    >{app.exporting ? 'Exporting…' : 'Export PDF'}</button>
    <button class="danger" disabled={!app.cur || !app.canDelete(app.cur)} onclick={() => app.askDelete()} title="Delete selected instance(s) from disk (Del)">Delete</button>
  </header>

  {#if !hasData}
    <main class="landing">
      <div class="hero">
        <h1>Open a DICOM folder</h1>
        <p>Studies are grouped automatically, linked objects (SEG, SR, SC…) are nested under the image they reference, and segmentations draw on top of their source image.</p>
        <div class="cta">
          <button class="primary big" onclick={openFolder}>Open folder</button>
          <button class="big" onclick={() => fileInput.click()}>Open files</button>
          {#if demoAvailable}
            <button class="big" onclick={openDemo} disabled={demoLoading}>{demoLoading ? 'Loading demo…' : 'Try the demo case'}</button>
          {/if}
        </div>
        <p class="drop">…or drop a folder anywhere on this page.</p>
        <div class="notes">
          <div><b>Your files never leave this computer.</b> Everything is read and decoded locally in your browser; nothing is uploaded.</div>
          <div>{canPickDirectory ? 'Deleting instances from disk is available in this browser.' : 'This browser can read folders but not delete files. Use Chrome or Edge to delete instances from disk.'}</div>
          {#if desktopSize}
            <div>Prefer a desktop app? <a href={desktopUrl} download="DicomViewer.exe">Download DicomViewer.exe</a> for Windows ({(desktopSize / 1e6).toFixed(0)} MB, a single file, no install): it can also open <code>.dcm</code> files on double-click.</div>
          {/if}
          <div>Not for diagnostic use.</div>
        </div>
      </div>
    </main>
  {:else}
    <main class="layout">
      <section class="panel left">
        <div class="panel-title">Studies</div>
        <Tree {app} />
      </section>
      <section class="panel center">
        <!-- The viewer stays mounted so its canvas and caches survive switching to a report. -->
        <div class="pane" class:hidden={app.mode === 'sr'}><Viewer {app} /></div>
        {#if app.mode === 'sr'}<SrView {app} />{/if}
      </section>
      <section class="right">
        <div class="panel info">
          <div class="panel-title">Instance</div>
          <InfoPanel {app} />
        </div>
        <div class="panel tags">
          <div class="panel-title">DICOM tags</div>
          {#if app.record(app.cur)?.plain}
            <p class="no-tags">Image file: no DICOM tags.</p>
          {:else}
          <TagTable
            parsed={app.header}
            editable={!!app.header && !!app.cur}
            onedit={(row) => (app.tagEdit = { mode: 'edit', row })}
            ondelete={(row) => (app.tagDelete = row)}
            onadd={() => (app.tagEdit = { mode: 'add' })}
          />
          {/if}
        </div>
      </section>
    </main>
  {/if}

  <footer class="status">
    {#if app.scanning}
      <span>Scanning {app.progress.done.toLocaleString()} / {app.progress.total.toLocaleString()} files…</span>
      <div class="bar"><div style:width={`${(100 * app.progress.done) / Math.max(1, app.progress.total)}%`}></div></div>
    {:else if hasData}
      <span>{stats.instances} instance{stats.instances === 1 ? '' : 's'} · {stats.studies} stud{stats.studies === 1 ? 'y' : 'ies'} · {stats.linked} linked · {humanSize(stats.size)} — {app.label}</span>
    {:else}
      <span>Local-only DICOM viewer · not for diagnostic use</span>
    {/if}
  </footer>

  {#if dragging}
    <div class="dropzone"><div>Drop a DICOM folder</div></div>
  {/if}

  {#if app.confirm}
    {@const c = app.confirm}
    <div class="modal-bg" role="presentation" onclick={() => (app.confirm = null)}>
      <div class="modal" role="dialog" aria-modal="true" tabindex="-1" onclick={(e) => e.stopPropagation()} onkeydown={() => {}}>
        <h2>Permanently delete {c.recs.length} file{c.recs.length > 1 ? 's' : ''} from disk?</h2>
        <ul>
          {#each c.recs.slice(0, 8) as r}<li><b>{r.modality}</b> {title(r)} — {fileName(r)}</li>{/each}
          {#if c.recs.length > 8}<li>…and {c.recs.length - 8} more</li>{/if}
        </ul>
        {#if c.orphaned}<p>{c.orphaned} linked object(s) reference {c.recs.length > 1 ? 'these instances' : 'this instance'} and will lose their link.</p>{/if}
        {#if c.allowed}
          <p class="warn">This cannot be undone. The browser may ask you to allow editing this folder.</p>
        {:else}
          <p class="warn">This browser cannot delete these files. Open the folder in Chrome or Edge with "Open folder" or drag and drop.</p>
        {/if}
        <div class="modal-actions">
          <button onclick={() => (app.confirm = null)}>Cancel</button>
          <button class="danger solid" disabled={!c.allowed} onclick={() => app.doDelete()}>Delete</button>
        </div>
      </div>
    </div>
  {/if}

  {#if app.tagEdit}
    <TagEditor edit={app.tagEdit} {app} />
  {/if}

  {#if app.tagDelete}
    {@const row = app.tagDelete}
    <div class="modal-bg" role="presentation" onclick={() => (app.tagDelete = null)}>
      <div class="modal" role="dialog" aria-modal="true" tabindex="-1" onclick={(e) => e.stopPropagation()} onkeydown={() => {}}>
        <h2>Delete {row.name} {row.tag} from this file?</h2>
        {#if row.seq}<p>This removes the whole sequence and everything it contains.</p>{/if}
        <p class="sub">{app.canWrite(app.cur) ? 'The file on disk is rewritten; Ctrl+Z undoes it.' : 'This browser cannot write to the file: an edited copy will be downloaded.'}</p>
        <div class="modal-actions">
          <button onclick={() => (app.tagDelete = null)}>Cancel</button>
          <button
            class="danger solid"
            onclick={async () => {
              const r = app.tagDelete;
              app.tagDelete = null;
              try {
                await app.editTag({ kind: 'delete', path: r.path });
              } catch (e) {
                app.error = e.message || String(e);
              }
            }}>Delete tag</button>
        </div>
      </div>
    </div>
  {/if}

  {#if app.toast}<div class="toast">{app.toast}</div>{/if}
  {#if app.error}<button class="toast err" title="Dismiss" onclick={() => (app.error = '')}>{app.error}</button>{/if}
</div>

<style>
  .shell {
    height: 100%;
    display: flex;
    flex-direction: column;
    position: relative;
  }

  .toolbar {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 8px 10px;
    flex-wrap: wrap;
  }

  .brand {
    display: flex;
    align-items: center;
    gap: 8px;
    font-weight: 700;
    font-size: 14px;
    margin-right: 8px;
  }

  .dl {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    color: var(--link);
    text-decoration: none;
    border: 1px solid var(--border);
    border-radius: 7px;
    padding: 5px 10px;
    margin-right: 6px;
    white-space: nowrap;
  }

  .dl:hover {
    background: var(--card-hover);
    border-color: #333b49;
  }

  .notes a {
    color: var(--link);
  }

  .sep {
    width: 1px;
    height: 22px;
    background: var(--border);
    margin: 0 4px;
  }

  .grow {
    flex: 1;
  }

  .ctl {
    display: flex;
    align-items: center;
    gap: 6px;
    color: var(--sub);
    padding: 0 4px;
  }

  .ctl.dis {
    color: var(--dim);
  }

  .ctl input[type='range'] {
    width: 90px;
  }

  .layout {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(280px, 340px) 1fr minmax(340px, 430px);
    gap: 8px;
    padding: 0 10px;
  }

  .left,
  .center {
    min-width: 0;
  }

  .center {
    overflow: hidden;
  }

  .pane {
    flex: 1;
    min-height: 0;
    display: flex;
  }

  .pane.hidden {
    display: none;
  }

  .right {
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-height: 0;
    min-width: 0;
  }

  .info {
    flex: none;
    max-height: 55%;
    overflow-y: auto;
  }

  .tags {
    flex: 1;
  }

  .status {
    display: flex;
    align-items: center;
    gap: 12px;
    color: var(--sub);
    padding: 6px 14px;
    font-size: 12px;
    white-space: nowrap;
    overflow: hidden;
  }

  .status span {
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .bar {
    width: 200px;
    height: 5px;
    border-radius: 3px;
    background: var(--card);
    overflow: hidden;
  }

  .bar div {
    height: 100%;
    background: var(--accent);
    transition: width 0.2s;
  }

  .landing {
    flex: 1;
    display: grid;
    place-items: center;
    padding: 20px;
  }

  .hero {
    max-width: 620px;
    text-align: center;
  }

  .hero h1 {
    font-size: 30px;
    margin: 0 0 10px;
  }

  .hero p {
    color: var(--sub);
    font-size: 14px;
  }

  .cta {
    display: flex;
    gap: 10px;
    justify-content: center;
    margin-top: 22px;
  }

  button.big {
    padding: 10px 22px;
    font-size: 14px;
  }

  .drop {
    margin-top: 12px;
  }

  .notes {
    margin-top: 30px;
    display: grid;
    gap: 6px;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 14px 18px;
    text-align: left;
    color: var(--sub);
  }

  .notes b {
    color: var(--text);
  }

  .dropzone {
    position: absolute;
    inset: 8px;
    border: 2px dashed var(--accent);
    border-radius: 14px;
    background: rgba(14, 16, 20, 0.85);
    display: grid;
    place-items: center;
    font-size: 20px;
    font-weight: 600;
    pointer-events: none;
    z-index: 20;
  }

  .modal-bg {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.55);
    display: grid;
    place-items: center;
    z-index: 30;
  }

  .modal {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 20px 22px;
    width: min(560px, calc(100vw - 32px));
    box-shadow: 0 20px 60px rgba(0, 0, 0, 0.5);
  }

  .modal h2 {
    margin: 0 0 10px;
    font-size: 16px;
  }

  .modal ul {
    margin: 0;
    padding-left: 18px;
    color: var(--sub);
  }

  .warn {
    color: var(--danger);
  }

  .sub {
    color: var(--sub);
  }

  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
    margin-top: 14px;
  }

  button.danger.solid:not(:disabled) {
    background: var(--danger);
    border-color: var(--danger);
    color: #fff;
  }

  .toast {
    position: fixed;
    bottom: 34px;
    left: 50%;
    transform: translateX(-50%);
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 9px;
    padding: 8px 16px;
    z-index: 40;
    box-shadow: 0 8px 30px rgba(0, 0, 0, 0.4);
  }

  .toast.err {
    border-color: var(--danger);
    color: var(--danger);
    bottom: 80px;
    cursor: pointer;
  }
</style>
