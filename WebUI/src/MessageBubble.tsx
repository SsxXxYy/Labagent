import { memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";

interface MessageBubbleProps {
  role: "user" | "agent";
  content: string;
  messageId: string;
  blurAmount: number;
  isStreaming?: boolean;
  clearing?: boolean;
}

export default memo(function MessageBubble({ role, content, messageId, blurAmount, isStreaming, clearing }: MessageBubbleProps) {
  const isUser = role === "user";

  return (
    <div
      data-message-id={messageId}
      className={`flex justify-center mb-3 ${clearing ? "animate-[clearBubble_0.8s_ease-in_forwards]" : ""}`}
      style={clearing ? {} : {
        filter: `blur(${blurAmount}px)`,
        opacity: Math.max(0.2, 1 - blurAmount * 0.1),
      }}
    >
      <div
        className={`max-w-[98%] px-2 py-3 leading-relaxed ${
          isUser
            ? "text-xs text-white/45"
            : "text-base text-white/90 font-medium prose-headings:text-white/95 prose-code:text-cyan-300 prose-pre:text-cyan-200"
        }`}
      >
        <ReactMarkdown
          remarkPlugins={[remarkGfm, remarkMath]}
          rehypePlugins={[rehypeKatex]}
        >
          {content}
        </ReactMarkdown>
        {isStreaming && (
          <span className="inline-block w-2.5 h-5 ml-1 bg-blue-400 animate-pulse rounded-sm align-middle" />
        )}
      </div>
    </div>
  );
});
