// WebSocket connection to the backend (/ws): JSON events {topic, data} and binary stream messages.
// Reconnects automatically; the backend sends a snapshot of every service after each (re)connect.

export type EventHandler = (topic: string, data: any) => void;
export type BinaryHandler = (data: ArrayBuffer) => void;

const RECONNECT_MIN_MS = 300;
const RECONNECT_MAX_MS = 5000;
const WS_CLOSE_UNAUTHORIZED = 4401;

export class EventSocket {
  private ws: WebSocket | null = null;
  private handlers: EventHandler[] = [];
  private binaryHandlers: BinaryHandler[] = [];
  private delay = RECONNECT_MIN_MS;
  private topics: string[] | null;
  private closed = false;
  onOpenChange: (open: boolean) => void = () => {};

  constructor(topics: string[] | null = null) {
    this.topics = topics;
  }

  on(handler: EventHandler) {
    this.handlers.push(handler);
  }

  onBinary(handler: BinaryHandler) {
    this.binaryHandlers.push(handler);
  }

  connect() {
    this.closed = false;
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${protocol}//${location.host}/ws`);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onopen = () => {
      this.delay = RECONNECT_MIN_MS;
      if (this.topics) ws.send(JSON.stringify({ type: "subscribe", topics: this.topics }));
      this.onOpenChange(true);
    };
    ws.onmessage = (event) => {
      if (typeof event.data === "string") {
        let message: { topic: string; data: any };
        try {
          message = JSON.parse(event.data);
        } catch {
          return;
        }
        for (const handler of this.handlers) handler(message.topic, message.data);
      } else {
        for (const handler of this.binaryHandlers) handler(event.data as ArrayBuffer);
      }
    };
    ws.onclose = (event) => {
      this.onOpenChange(false);
      this.ws = null;
      if (this.closed) return;
      if (event.code === WS_CLOSE_UNAUTHORIZED) {
        location.reload();      // shows the login page of the server
        return;
      }
      setTimeout(() => this.connect(), this.delay);
      this.delay = Math.min(RECONNECT_MAX_MS, this.delay * 2);
    };
  }

  close() {
    this.closed = true;
    this.ws?.close();
  }
}
