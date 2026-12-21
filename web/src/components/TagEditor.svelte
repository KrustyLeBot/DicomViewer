<script>
  import { formatTag, humanName, tagInfo } from '../lib/dicom.js';
  import { TEXT_VR, VRS, defaultVr, isCritical, parseTag, validate } from '../lib/edit.js';

  // edit: { mode: 'edit', row } or { mode: 'add' }
  let { edit, app } = $props();
  const adding = edit.mode === 'add';
  const row = edit.row;

  let tagText = $state('');
  let vr = $state(adding ? 'LO' : row.vr);
  let value = $state(adding ? '' : row.raw);
  let confirmed = $state(false);
  let error = $state('');
  let busy = $state(false);

  const critical = !adding && isCritical(row.tagHex);
  const multiline = $derived(TEXT_VR.has(vr) || value.length > 80 || value.includes('\n'));
  const resolved = $derived.by(() => {
    if (!adding) return null;
    try {
      const t = parseTag(tagText);
      return { tag: t, name: tagInfo(t)?.[1] || 'Private / unknown tag' };
    } catch {
      return null;
    }
  });

  $effect(() => {
    if (resolved) vr = defaultVr(resolved.tag);
  });

  // Keywords for autocomplete are only built once the user starts typing one.
  let keywords = $state([]);
  function onTagInput() {
    if (keywords.length || !/^[A-Za-z]/.test(tagText)) return;
    import('../lib/dict.json').then((m) => (keywords = Object.values(m.default).map((v) => v[1]).sort()));
  }

  async function save() {
    error = '';
    try {
      if (adding && !resolved) parseTag(tagText);
      validate(vr, value);
    } catch (e) {
      error = e.message;
      return;
    }
    if (critical && !confirmed) {
      error = 'Tick the confirmation to change this tag.';
      return;
    }
    busy = true;
    try {
      const op = adding ? { kind: 'add', tag: resolved.tag, vr, value } : { kind: 'set', path: row.path, value };
      await app.editTag(op);
      app.tagEdit = null;
    } catch (e) {
      error = e.message || String(e);
    } finally {
      busy = false;
    }
  }

  function onKey(e) {
    if (e.key === 'Escape') app.tagEdit = null;
    if (e.key === 'Enter' && (e.ctrlKey || !multiline)) {
      e.preventDefault();
      save();
    }
  }
</script>

<div class="modal-bg" role="presentation" onclick={() => (app.tagEdit = null)}>
  <div class="modal" role="dialog" aria-modal="true" tabindex="-1" onclick={(e) => e.stopPropagation()} onkeydown={onKey}>
    <h2>{adding ? 'Add tag' : 'Edit tag'}</h2>
    <div class="form">
      <span>Tag</span>
      {#if adding}
        <div>
          <!-- svelte-ignore a11y_autofocus -->
          <input type="text" list="dicom-keywords" placeholder="Keyword (InstitutionName) or tag (0008,0080)" bind:value={tagText} oninput={onTagInput} autofocus />
          <datalist id="dicom-keywords">{#each keywords as k}<option value={k}></option>{/each}</datalist>
          {#if resolved}<small>{formatTag(resolved.tag)} · {humanName(resolved.name)}</small>{/if}
        </div>
      {:else}
        <div><code>{row.tag}</code> {row.name}</div>
      {/if}
      <span>VR</span>
      {#if adding}
        <select bind:value={vr}>{#each VRS as v}<option>{v}</option>{/each}</select>
      {:else}
        <div>{row.vr}</div>
      {/if}
      <span>Value</span>
      {#if multiline}
        <textarea rows="6" bind:value></textarea>
      {:else}
        <!-- svelte-ignore a11y_autofocus -->
        <input type="text" bind:value autofocus={!adding} />
      {/if}
    </div>
    <p class="hint">Separate multiple values with a backslash (\). The file on disk is rewritten when you save; Ctrl+Z undoes the last edit.</p>
    {#if critical}
      <p class="warn">This tag identifies the instance or describes its pixels. Changing it can break links between objects or make the image unreadable.</p>
      <label class="check"><input type="checkbox" bind:checked={confirmed} /> I understand, change it anyway</label>
    {/if}
    {#if !app.canWrite(app.cur)}
      <p class="warn">This browser cannot write to the file: an edited copy will be downloaded instead.</p>
    {/if}
    {#if error}<p class="error">{error}</p>{/if}
    <div class="actions">
      <button onclick={() => (app.tagEdit = null)}>Cancel</button>
      <button class="primary" disabled={busy} onclick={save}>{busy ? 'Saving…' : 'Save'}</button>
    </div>
  </div>
</div>

<style>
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
    width: min(600px, calc(100vw - 32px));
    box-shadow: 0 20px 60px rgba(0, 0, 0, 0.5);
  }

  h2 {
    margin: 0 0 14px;
    font-size: 16px;
  }

  .form {
    display: grid;
    grid-template-columns: 60px 1fr;
    gap: 10px 12px;
    align-items: center;
  }

  .form > span {
    color: var(--sub);
    text-align: right;
  }

  small {
    color: var(--sub);
    display: block;
    margin-top: 4px;
  }

  code {
    font-family: Consolas, monospace;
    color: var(--sub);
    margin-right: 6px;
  }

  textarea {
    width: 100%;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 7px;
    padding: 8px 10px;
    font: inherit;
    color: inherit;
    resize: vertical;
    outline: none;
  }

  textarea:focus {
    border-color: var(--accent);
  }

  select {
    justify-self: start;
  }

  .hint {
    color: var(--sub);
    font-size: 12px;
    margin: 12px 0 0;
  }

  .warn,
  .error {
    color: var(--danger);
    margin: 10px 0 0;
  }

  .check {
    display: flex;
    gap: 8px;
    align-items: center;
    margin-top: 6px;
  }

  .actions {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
    margin-top: 16px;
  }
</style>
