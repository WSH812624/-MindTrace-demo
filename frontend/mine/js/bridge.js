/** Canonical Node event stream. IDs, not timestamps, determine duplication. */
export class EventBridge {
    constructor(onEvent, onState = () => {}, { threadId = '' } = {}) {
        Object.assign(this, { onEvent, onState, threadId, es: null, poller: null, retry: null,
            cursor: '', seen: new Set(), connected: false, closed: false, polling: false });
    }
    url(route) {
        return `/api/mine/${route}?${new URLSearchParams({ threadId: this.threadId, after: this.cursor })}`;
    }
    consume(data) {
        if (!data || (this.threadId && data.threadId !== this.threadId)) return;
        if (!data.eventId || this.seen.has(data.eventId)) return;
        if (!['question', 'event', 'state', 'mark'].includes(data.type)) return;
        this.onEvent(data);
        this.seen.add(data.eventId);
        if (this.seen.size > 2000) this.seen.delete(this.seen.values().next().value);
        this.cursor = data.eventId;
    }
    connect() { this.closed = false; this.openSSE(); }
    openSSE() {
        if (this.closed || this.es) return;
        this.onState('connecting');
        try {
            const es = this.es = new EventSource(this.url('stream'));
            es.onopen = () => {
                if (this.closed) return;
                this.connected = true;
                this.stopPolling();
                this.onState('connected');
            };
            es.onmessage = msg => {
                try { this.consume(JSON.parse(msg.data)); }
                catch { this.onState('event-error'); }
            };
            es.addEventListener?.('gap', () => this.onState('gap'));
            es.onerror = () => {
                if (this.closed) return;
                this.connected = false;
                this.onState('disconnected');
                es.close(); this.es = null;
                this.startPolling(); clearTimeout(this.retry);
                this.retry = setTimeout(() => this.openSSE(), 4000);
            };
        } catch { this.es = null; this.onState('unsupported'); this.startPolling(); }
    }
    async poll() {
        if (this.closed || this.polling) return;
        this.polling = true;
        try {
            const r = await fetch(this.url('state'), { signal: AbortSignal.timeout(6000) });
            if (!r.ok) throw new Error('state unavailable');
            const s = await r.json();
            if (this.closed) return;
            for (const evt of s.recent || []) this.consume(evt);
            this.onState(s.gap ? 'gap' : 'polling');
        } catch { if (!this.closed) this.onState('disconnected'); }
        finally { this.polling = false; }
    }
    startPolling() {
        if (this.poller || this.closed) return;
        this.poll(); this.poller = setInterval(() => this.poll(), 1500);
    }
    stopPolling() { clearInterval(this.poller); this.poller = null; }
    disconnect() {
        this.closed = true; this.connected = false;
        this.es?.close(); this.es = null; this.stopPolling();
        clearTimeout(this.retry); this.retry = null;
    }
    static async send(node, intensity = 0.9, extra = {}) {
        return fetch('/api/mine/event', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ node, intensity, ...extra }),
        }).then(r => r.json());
    }
}
