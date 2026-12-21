<script>
  import { onDestroy, onMount } from 'svelte';
  import { ViewerEngine } from '../lib/viewer.js';

  let { app } = $props();
  let canvas;

  onMount(() => {
    app.engine = new ViewerEngine(canvas, {
      onWindowDrag: (dx, dy) => app.windowDrag(dx, dy),
      onProbe: (x, y) => app.onProbe(x, y),
      onFrameStep: (d) => app.setFrame(app.frame + d),
      onZoom: (s) => {
        app.zoom = s;
        app.updateCorners();
      },
    });
    app.refresh();
  });

  onDestroy(() => {
    app.engine?.destroy();
    app.engine = null;
  });

  const bl = $derived(app.probe ? [...app.corners.bl, app.probe] : app.corners.bl);
</script>

<div class="viewer">
  <canvas bind:this={canvas} tabindex="0"></canvas>
  {#if app.mode && app.mode !== 'sr' && !app.message && app.corners.tl.length}
    <div class="corner tl">
      {#each app.corners.tl as l, i}<div class:b={i === 0}>{l}</div>{/each}
      {#if app.legend.length}
        <div class="legend">
          {#each app.legend as s}<div><span class="sw" style:background={s.color}></span>{s.label}</div>{/each}
        </div>
      {/if}
    </div>
    <div class="corner tr">{#each app.corners.tr as l, i}<div class:b={i === 0}>{l}</div>{/each}</div>
    <div class="corner bl">{#each bl as l}<div>{l}</div>{/each}</div>
    <div class="corner br">{#each app.corners.br as l}<div>{l}</div>{/each}</div>
  {/if}
  {#if app.message}
    <div class="message">{app.message}</div>
  {/if}
  {#if app.loading}
    <div class="spinner"></div>
  {/if}
  {#if app.nframes > 1}
    <div class="framebar">
      <button onclick={() => app.setFrame(app.frame - 1)} aria-label="Previous frame">‹</button>
      <input type="range" min="0" max={app.nframes - 1} value={app.frame} oninput={(e) => app.setFrame(+e.currentTarget.value)} />
      <button onclick={() => app.setFrame(app.frame + 1)} aria-label="Next frame">›</button>
      <span>{app.frame + 1} / {app.nframes}</span>
    </div>
  {/if}
</div>

<style>
  .viewer {
    position: relative;
    flex: 1;
    min-height: 0;
    border-radius: var(--radius);
    overflow: hidden;
    background: #050608;
  }

  canvas {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    display: block;
    outline: none;
    touch-action: none;
  }

  .corner {
    position: absolute;
    pointer-events: none;
    background: rgba(8, 10, 14, 0.72); /* no backdrop blur: it is recomputed on every redraw of the canvas below */
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 12px;
    line-height: 17px;
    color: #dce2ec;
    max-width: 45%;
  }

  .corner:empty {
    display: none;
  }

  .corner div {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .corner .b {
    font-weight: 600;
  }

  .tl {
    top: 14px;
    left: 14px;
  }

  .tr {
    top: 14px;
    right: 14px;
    text-align: right;
  }

  .bl {
    bottom: 14px;
    left: 14px;
  }

  .br {
    bottom: 14px;
    right: 14px;
    text-align: right;
  }

  .viewer:has(.framebar) .bl,
  .viewer:has(.framebar) .br {
    bottom: 60px;
  }

  .legend {
    margin-top: 6px;
  }

  .legend div {
    display: flex;
    align-items: center;
    gap: 7px;
  }

  .sw {
    width: 12px;
    height: 12px;
    border-radius: 3px;
    flex: none;
  }

  .message {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    padding: 20px;
    text-align: center;
    font-size: 16px;
    font-weight: 600;
    pointer-events: none;
  }

  .spinner {
    position: absolute;
    left: 50%;
    top: 50%;
    width: 38px;
    height: 38px;
    margin: -19px 0 0 -19px;
    border-radius: 50%;
    border: 3px solid rgba(255, 255, 255, 0.15);
    border-top-color: var(--accent);
    animation: spin 0.8s linear infinite;
    pointer-events: none;
  }

  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }

  .framebar {
    position: absolute;
    left: 50%;
    bottom: 14px;
    transform: translateX(-50%);
    display: flex;
    align-items: center;
    gap: 8px;
    background: rgba(20, 23, 29, 0.92);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 6px 10px;
    width: min(520px, 70%);
  }

  .framebar input {
    flex: 1;
  }

  .framebar span {
    color: var(--sub);
    min-width: 56px;
    text-align: right;
  }

  .framebar button {
    padding: 2px 10px;
  }
</style>
