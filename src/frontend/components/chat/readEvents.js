// Reads an NDJSON response, one JSON object per line, and calls onEvent with each object as it
// arrives. A line can be split across two network chunks and a character across two reads, so the
// bytes are decoded in stream mode and only complete lines are parsed.
export async function readEvents(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    const lines = buffer.split("\n");
    buffer = lines.pop(); // what follows the last newline: maybe half a line
    for (const line of lines) {
      if (line.trim()) onEvent(JSON.parse(line));
    }
    if (done) break;
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer));
}
