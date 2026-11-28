from dataclasses import dataclass


def _tokens(text: str) -> tuple[list[str], str]:
    stripped = text.strip()
    if any(character.isspace() for character in stripped):
        return stripped.split(), " "
    if any(ord(character) > 127 for character in stripped):
        return list(stripped), ""
    return ([stripped] if stripped else []), ""


def common_word_prefix(left: str, right: str) -> str:
    """Find a shared prefix using words or code points for no-space scripts."""
    left_tokens, left_separator = _tokens(left)
    right_tokens, right_separator = _tokens(right)
    if left_separator != right_separator:
        return ""
    common: list[str] = []
    for left_token, right_token in zip(left_tokens, right_tokens, strict=False):
        if left_token != right_token:
            break
        common.append(left_token)
    return left_separator.join(common)


def remove_repeated_boundary(previous: str, current: str) -> str:
    """Remove a short suffix/prefix overlap introduced by audio chunk overlap."""
    previous_tokens, previous_separator = _tokens(previous)
    current_tokens, current_separator = _tokens(current)
    if previous_separator != current_separator:
        return current.strip()
    max_overlap = min(len(previous_tokens), len(current_tokens), 12)
    for count in range(max_overlap, 0, -1):
        if not previous_separator and count < 2:
            continue
        if previous_tokens[-count:] == current_tokens[:count]:
            return current_separator.join(current_tokens[count:]).strip()
    return current.strip()


@dataclass(frozen=True)
class StabilizedTranscript:
    stable: str
    unstable: str


class TranscriptStabilizer:
    """Commit only the prefix repeated by consecutive ASR hypotheses."""

    def __init__(self) -> None:
        self._previous = ""
        self._stable = ""

    def update(self, hypothesis: str) -> StabilizedTranscript:
        hypothesis = hypothesis.strip()
        repeated = common_word_prefix(self._previous, hypothesis)
        repeated_tokens, _ = _tokens(repeated)
        stable_tokens, _ = _tokens(self._stable)
        if len(repeated_tokens) > len(stable_tokens):
            self._stable = repeated
        stable_tokens, _ = _tokens(self._stable)
        hypothesis_tokens, separator = _tokens(hypothesis)
        if hypothesis_tokens[: len(stable_tokens)] == stable_tokens:
            unstable = separator.join(hypothesis_tokens[len(stable_tokens) :])
        else:
            unstable = hypothesis
        self._previous = hypothesis
        return StabilizedTranscript(stable=self._stable, unstable=unstable)

    def finalize(self, hypothesis: str | None = None) -> str:
        final_text = (hypothesis if hypothesis is not None else self._previous).strip()
        self.reset()
        return final_text

    def reset(self) -> None:
        self._previous = ""
        self._stable = ""
