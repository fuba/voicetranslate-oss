globalThis.VoiceTranslateCaptionState = class CaptionState {
  #partial = null;
  #final = [];
  #maxFinal;
  #maxArchive;
  #maxPinned;
  #pinned = new Map();

  constructor({ maxFinal = 3, maxArchive = 12, maxPinned = 8 } = {}) {
    this.#maxFinal = maxFinal;
    this.#maxArchive = Math.max(maxFinal, maxArchive);
    this.#maxPinned = Math.max(1, maxPinned);
  }

  apply(message) {
    if (message.type === "clear") {
      this.#partial = null;
      this.#final = [];
      this.#pinned.clear();
      return;
    }

    const caption = {
      source: message.source ?? "",
      translated: message.translated ?? "",
    };
    if (typeof message.captionId === "string" && message.captionId) {
      caption.captionId = message.captionId;
    }

    if (message.type === "partial") {
      this.#partial = caption;
      return;
    }

    if (message.type === "final") {
      this.#partial = null;
      if (caption.captionId) {
        this.#final = this.#final.filter(
          (existing) => existing.captionId !== caption.captionId,
        );
        this.#pinned.set(caption.captionId, this.#pinned.get(caption.captionId) ?? "pending");
        this.#trimPinned();
      }
      this.#final.push(caption);
      this.#trimArchive();
    }
  }

  pin(captionId, state = "queued") {
    if (this.#final.some((caption) => caption.captionId === captionId)) {
      this.#pinned.set(captionId, state === "active" ? "active" : "queued");
      this.#trimPinned();
    }
  }

  release(captionId) {
    this.#pinned.delete(captionId);
    this.#trimArchive();
  }

  snapshot() {
    return {
      partial: this.#partial ? { ...this.#partial } : null,
      final: this.#visibleFinal().map((caption) => ({
        ...caption,
        ...(this.#pinned.has(caption.captionId) ? { speechPending: true } : {}),
        ...(this.#pinned.get(caption.captionId) === "active" ? { speechActive: true } : {}),
      })),
    };
  }

  #visibleFinal() {
    const active = this.#final.filter(
      (caption) => this.#pinned.get(caption.captionId) === "active",
    ).slice(-this.#maxFinal);
    const selected = new Set(active);
    for (let index = this.#final.length - 1; index >= 0 && selected.size < this.#maxFinal; index -= 1) {
      selected.add(this.#final[index]);
    }
    return this.#final.filter((caption) => selected.has(caption));
  }

  #trimArchive() {
    const recentStart = Math.max(0, this.#final.length - this.#maxArchive);
    this.#final = this.#final.filter(
      (caption, index) => index >= recentStart || this.#pinned.has(caption.captionId),
    );
  }

  #trimPinned() {
    while (this.#pinned.size > this.#maxPinned) {
      const removable = [...this.#pinned].find(([, state]) => state !== "active")
        ?? this.#pinned.entries().next().value;
      this.#pinned.delete(removable[0]);
    }
  }
};
