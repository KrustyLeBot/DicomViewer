<script>
  import { fileName, title } from '../lib/index.js';

  let { uid, app, big = false } = $props();
  const rec = $derived.by(() => {
    app.rev;
    return app.record(uid);
  });
  const thumb = $derived(app.thumbs.get(uid));
</script>

{#if rec}
  <button class="ref" class:big onclick={() => app.select(uid)} title="Open this instance">
    {#if thumb}<img src={thumb} alt="" />{/if}
    <span><b>{rec.modality}</b> · {title(rec)}</span>
    <small>{fileName(rec)}</small>
  </button>
{:else}
  <span class="missing">{uid}<br /><small>not in folder</small></span>
{/if}

<style>
  .ref {
    display: inline-flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 4px;
    background: var(--card);
    padding: 8px;
    color: var(--link);
    margin: 2px 6px 2px 0;
    text-align: left;
  }

  .ref img {
    height: 64px;
    border-radius: 6px;
  }

  .ref.big img {
    height: 130px;
  }

  small {
    color: var(--dim);
  }

  .missing {
    color: var(--dim);
    font-family: Consolas, monospace;
    font-size: 11px;
  }
</style>
