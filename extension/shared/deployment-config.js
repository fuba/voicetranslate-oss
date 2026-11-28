const injectedWebsocketUrl = "__VOICETRANSLATE_WEBSOCKET_URL__";

export const DEFAULT_WEBSOCKET_URL = injectedWebsocketUrl.startsWith("__")
  ? "ws://localhost:8765/ws"
  : injectedWebsocketUrl;
