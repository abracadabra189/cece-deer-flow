import { LoaderIcon } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { readPreviewFile } from "@/core/artifacts/binary-preview";
import { checkCodeFile, getFileExtension } from "@/core/utils/files";

import { ArtifactFilePreview } from "./artifact-file-preview";
import type { ComposerAttachmentPreview as ComposerAttachmentPreviewData } from "./composer-attachment-preview-event";
import { PluginArtifactPreview } from "./plugin-artifact-preview";

const IMAGE_EXTENSIONS = new Set([
  "apng",
  "avif",
  "bmp",
  "gif",
  "ico",
  "jpg",
  "jpeg",
  "png",
  "svg",
  "webp",
]);
const AUDIO_EXTENSIONS = new Set(["aac", "flac", "m4a", "mp3", "ogg", "wav"]);
const VIDEO_EXTENSIONS = new Set(["m4v", "mov", "mp4", "webm"]);
const TEXT_EXTENSIONS = new Set([
  "conf",
  "csv",
  "css",
  "html",
  "htm",
  "ini",
  "js",
  "json",
  "log",
  "md",
  "py",
  "sql",
  "ts",
  "tsx",
  "txt",
  "xml",
  "yaml",
  "yml",
]);
const OFFICE_EXTENSIONS = new Set(["docx", "pptx", "xlsx"]);

function UnsupportedPreview() {
  return (
    <div className="cecemate-artifact-unsupported">
      <span aria-hidden="true" />
      <p>文件格式不支持预览</p>
    </div>
  );
}

function decodeText(bytes: ArrayBuffer) {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    try {
      return new TextDecoder("gb18030").decode(bytes);
    } catch {
      return new TextDecoder().decode(bytes);
    }
  }
}

export function ComposerAttachmentPreview({
  preview,
}: {
  preview: ComposerAttachmentPreviewData;
}) {
  const extension = getFileExtension(preview.filename);
  const mediaType = preview.mediaType?.toLowerCase() ?? "";
  const needsText =
    mediaType.startsWith("text/") || TEXT_EXTENSIONS.has(extension);
  const [textContent, setTextContent] = useState<string>();
  const [textFailed, setTextFailed] = useState(false);
  const readFileBytes = useCallback(
    async (signal: AbortSignal) => {
      signal.throwIfAborted();
      if (preview.file) {
        const bytes = await preview.file.arrayBuffer();
        signal.throwIfAborted();
        return bytes;
      }
      return (await readPreviewFile(preview.url, signal)).bytes;
    },
    [preview.file, preview.url],
  );

  useEffect(() => {
    if (!needsText) {
      setTextContent(undefined);
      setTextFailed(false);
      return;
    }
    const controller = new AbortController();
    setTextContent(undefined);
    setTextFailed(false);
    void readFileBytes(controller.signal).then(
      (bytes) => {
        if (!controller.signal.aborted) setTextContent(decodeText(bytes));
      },
      () => {
        if (!controller.signal.aborted) setTextFailed(true);
      },
    );
    return () => controller.abort();
  }, [needsText, readFileBytes]);

  if (mediaType.startsWith("image/") || IMAGE_EXTENSIONS.has(extension)) {
    return (
      <div className="cecemate-artifact-image-preview">
        <img alt={preview.filename} src={preview.url} />
      </div>
    );
  }

  if (mediaType.startsWith("video/") || VIDEO_EXTENSIONS.has(extension)) {
    return (
      <div className="cecemate-composer-media-preview">
        <video controls src={preview.url}>
          <track kind="captions" />
        </video>
      </div>
    );
  }

  if (mediaType.startsWith("audio/") || AUDIO_EXTENSIONS.has(extension)) {
    return (
      <div className="cecemate-composer-media-preview">
        <audio controls src={preview.url} />
      </div>
    );
  }

  if (mediaType === "application/pdf" || extension === "pdf") {
    return (
      <iframe
        className="cecemate-artifact-browser-preview size-full"
        src={preview.url}
        title={preview.filename}
      />
    );
  }

  if (OFFICE_EXTENSIONS.has(extension)) {
    return (
      <PluginArtifactPreview
        fallback={<UnsupportedPreview />}
        filepath={preview.filename}
        readFileBytes={readFileBytes}
        threadId={preview.threadId}
      />
    );
  }

  if (needsText) {
    if (textFailed) return <UnsupportedPreview />;
    if (textContent === undefined) {
      return (
        <div className="text-muted-foreground flex size-full items-center justify-center gap-2 text-sm">
          <LoaderIcon className="size-4 animate-spin" />
          正在加载预览…
        </div>
      );
    }
    const language = checkCodeFile(preview.filename).language ?? "text";
    if (
      language === "markdown" ||
      language === "html" ||
      language === "csv" ||
      language === "tsv"
    ) {
      return (
        <ArtifactFilePreview
          active
          content={textContent}
          language={language}
          scrollKey={preview.id}
          url={preview.url}
        />
      );
    }
    return (
      <pre className="size-full overflow-auto bg-white p-4 font-mono text-sm whitespace-pre-wrap">
        {textContent}
      </pre>
    );
  }

  return <UnsupportedPreview />;
}
