// Worker pool with two priority lanes: what the user is looking at always jumps
// ahead of background scanning, thumbnails and prefetch.
import DicomWorker from '../workers/dicom.worker.js?worker';

export class Pool {
  constructor(size = Math.max(2, Math.min(8, (navigator.hardwareConcurrency || 4) - 1))) {
    this.workers = [];
    this.idle = [];
    this.high = [];
    this.low = [];
    this.pending = new Map();
    this.seq = 0;
    this.generation = 0;
    for (let i = 0; i < size; i++) {
      const w = new DicomWorker();
      w.onmessage = (e) => this._done(w, e.data);
      w.onerror = (e) => this._crash(w, e);
      this.workers.push(w);
      this.idle.push(w);
    }
  }

  get size() {
    return this.workers.length;
  }

  /** Queue a task; resolves with the worker result. */
  run(op, payload, { priority = 'low', key = null } = {}) {
    return new Promise((resolve, reject) => {
      const task = { id: ++this.seq, op, payload, key, resolve, reject, gen: this.generation };
      (priority === 'high' ? this.high : this.low).push(task);
      this._pump();
    });
  }

  /** Drops queued work (e.g. when another folder is opened). Running tasks finish but are ignored. */
  reset() {
    this.generation++;
    for (const t of [...this.high, ...this.low]) t.reject(new DOMException('cancelled', 'AbortError'));
    this.high = [];
    this.low = [];
  }

  /** Moves an already queued low-priority task for the same key to the front. */
  promote(match) {
    const i = this.low.findIndex(match);
    if (i >= 0) this.high.push(...this.low.splice(i, 1));
  }

  _pump() {
    while (this.idle.length && (this.high.length || this.low.length)) {
      const task = this.high.shift() || this.low.shift();
      const w = this.idle.pop();
      w.task = task;
      this.pending.set(task.id, task);
      w.postMessage({ id: task.id, op: task.op, ...task.payload });
    }
  }

  _done(w, msg) {
    const task = this.pending.get(msg.id);
    this.pending.delete(msg.id);
    w.task = null;
    this.idle.push(w);
    this._pump();
    if (!task) return;
    if (task.gen !== this.generation) return task.reject(new DOMException('cancelled', 'AbortError'));
    if (msg.ok) task.resolve(msg.result);
    else task.reject(new Error(msg.error));
  }

  _crash(w, e) {
    const task = w.task;
    if (task) {
      this.pending.delete(task.id);
      task.reject(new Error(e.message || 'Worker crashed'));
    }
    // Replace the dead worker so the pool keeps its size.
    const i = this.workers.indexOf(w);
    w.terminate();
    const nw = new DicomWorker();
    nw.onmessage = (ev) => this._done(nw, ev.data);
    nw.onerror = (ev) => this._crash(nw, ev);
    this.workers[i] = nw;
    this.idle.push(nw);
    this._pump();
  }
}
