globalThis.VoiceTranslateCaptionDensity = (text) => {
  const length = Array.from(text).length;
  if (length > 220) {
    return "micro";
  }
  if (length > 120) {
    return "compact";
  }
  if (length > 60) {
    return "dense";
  }
  return "normal";
};
