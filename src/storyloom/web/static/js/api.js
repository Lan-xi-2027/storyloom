import { errorMessage } from './components.js';
import { language } from './i18n.js';

export async function api(path, options = {}) {
  const isForm = options.body instanceof FormData;
  const response = await fetch(path, {
    ...options,
    headers: {
      'Accept-Language': language(),
      ...(isForm ? {} : { 'Content-Type': 'application/json' }),
      ...(options.headers || {}),
    },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const error = new Error(errorMessage(body));
    error.detail = body.detail;
    error.status = response.status;
    throw error;
  }
  if (response.status === 204) return null;
  return response.json();
}

export async function streamWriting(payload, { onDelta, onDone, onError, signal }) {
  const response = await fetch('/api/writing/generate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Accept-Language': language() },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(errorMessage(body));
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const events = buffer.split('\n\n');
    buffer = events.pop();
    for (const block of events) {
      const eventName = block.split('\n').find(line => line.startsWith('event:'))?.slice(6).trim();
      const dataLine = block.split('\n').find(line => line.startsWith('data:'));
      if (!dataLine) continue;
      const data = JSON.parse(dataLine.slice(5));
      if (eventName === 'delta') onDelta(data.text || '');
      if (eventName === 'done') onDone?.();
      if (eventName === 'error') onError?.(data);
    }
  }
}

export async function streamAgent(sessionId, payload, {
  onDelta, onToolCall, onToolResult, onDone, onCancelled, onError, signal,
}) {
  const response = await fetch(`/api/agent/sessions/${sessionId}/messages`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Accept-Language': language() },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(errorMessage(body));
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split('\n\n');
    buffer = blocks.pop();
    for (const block of blocks) {
      const lines = block.split('\n');
      const eventName = lines.find(line => line.startsWith('event:'))?.slice(6).trim();
      const dataLine = lines.find(line => line.startsWith('data:'));
      if (!eventName || !dataLine) continue;
      let data = {};
      try { data = JSON.parse(dataLine.slice(5)); } catch { data = {}; }
      if (eventName === 'delta') onDelta?.(data.text || '');
      if (eventName === 'tool_call') onToolCall?.(data);
      if (eventName === 'tool_result') onToolResult?.(data);
      if (eventName === 'done') onDone?.();
      if (eventName === 'cancelled') onCancelled?.();
      if (eventName === 'error') onError?.(data);
    }
  }
}
