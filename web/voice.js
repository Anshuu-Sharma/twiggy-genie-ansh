export function voiceNote({ dialog, element, button, token, onText }) {
  const info = element(
    "p",
    "Transcribe a short recording with Gemini. You can review the words before sending your order.",
  );
  const input = element("input");
  input.type = "file";
  input.accept =
    "audio/wav,audio/x-wav,audio/mpeg,audio/ogg,audio/flac,.wav,.mp3,.ogg,.flac";
  input.setAttribute("aria-label", "Voice recording");
  const status = element("p", "", "secondary");
  status.setAttribute("role", "status");
  const send = button(
    "Transcribe recording",
    async () => {
      const file = input.files[0];
      if (!file || file.size > 2 * 1024 * 1024) {
        status.textContent = "Choose a WAV, MP3, Ogg or FLAC file up to 2 MiB.";
        return;
      }
      send.disabled = true;
      status.textContent = "";
      send.textContent = "Transcribing…";
      const types = {
        wav: "audio/wav",
        mp3: "audio/mpeg",
        ogg: "audio/ogg",
        flac: "audio/flac",
      };
      try {
        const response = await fetch("/api/voice/transcribe", {
          signal: AbortSignal.timeout(80000),
          method: "POST",
          headers: {
            Authorization: "Bearer " + token,
            "Content-Type":
              types[file.name.split(".").pop().toLowerCase()] || file.type,
          },
          body: file,
        });
        const result = await response.json();
        if (!response.ok) throw Error(result.detail || "Transcription failed");
        document.getElementById("modal").close();
        onText(result.transcript);
      } catch (error) {
        status.textContent = error.message || "Transcription failed. Try again.";
      } finally {
        send.disabled = false;
        send.textContent = "Transcribe recording";
      }
    },
    "primary full",
  );
  dialog("Transcribe a voice order", info, input, status, send);
}
