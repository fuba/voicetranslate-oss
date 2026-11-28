export function playbackRateForBacklog(backlogSeconds) {
  if (backlogSeconds >= 8) {
    return 1.3;
  }
  if (backlogSeconds >= 4) {
    return 1.2;
  }
  if (backlogSeconds >= 1.5) {
    return 1.1;
  }
  return 1;
}
