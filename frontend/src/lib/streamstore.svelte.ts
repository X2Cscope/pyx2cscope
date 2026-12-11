// The recording of the current stream: Roll in the Scope view (also the Workspace and the Dashboard).

import { app, onEvent, onStreamMessage } from "./state.svelte";
import { decodeStreamMessage, StreamBuffer } from "./streamdata";

export const recording = $state({
  buffer: null as StreamBuffer | null,
  version: 0,              // incremented on new samples (views redraw at their own rate)
  maxSeconds: 600,
  key: "",
});

function ensureBuffer(): StreamBuffer | null {
  const channels = app.stream?.channels ?? [];
  if (!channels.length) return null;
  const key = channels.join("|");
  if (!recording.buffer || recording.key !== key) {
    recording.buffer = new StreamBuffer(channels, recording.maxSeconds);
    recording.key = key;
  }
  return recording.buffer;
}

let lastSeq = 0;
onStreamMessage((data) => {
  const message = decodeStreamMessage(data);
  if (!message) return;
  if (message.seq <= lastSeq || message.seq === 1) {
    // a new stream started: new recording
    if (message.seq === 1 || message.seq < lastSeq) {
      recording.buffer = null;
      recording.key = "";
    }
  }
  lastSeq = message.seq;
  const buffer = ensureBuffer();
  if (!buffer) return;
  buffer.append(message);
  recording.version++;
});

// the backend dropped its recording (a new session): drop the one shown here too
onEvent((topic, data) => {
  if (topic === "stream_state" && !data.running && !data.recorded && recording.buffer) {
    recording.buffer = null;
    recording.key = "";
    recording.version++;
  }
});

export function setMaxSeconds(seconds: number) {
  recording.maxSeconds = seconds;
  if (recording.buffer) recording.buffer.maxSeconds = seconds;
}
