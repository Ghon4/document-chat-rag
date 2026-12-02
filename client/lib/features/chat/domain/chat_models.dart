class ChatResult {
  const ChatResult({required this.reply, required this.source});

  final String reply;
  final String source;
}

/// One event from POST /chat/stream.
sealed class ChatStreamEvent {
  const ChatStreamEvent();
}

/// The next piece of the reply.
class ChatStreamDelta extends ChatStreamEvent {
  const ChatStreamDelta(this.text);

  final String text;
}

/// The reply is complete. Always the last event of a successful stream.
class ChatStreamDone extends ChatStreamEvent {
  const ChatStreamDone(this.source);

  final String source;
}

/// The stream failed. Always the last event of a failed stream.
class ChatStreamError extends ChatStreamEvent {
  const ChatStreamError(this.message);

  final String message;
}
