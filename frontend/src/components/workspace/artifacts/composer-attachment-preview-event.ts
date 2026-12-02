export const COMPOSER_ATTACHMENT_PREVIEW_EVENT =
  "deerflow:composer-attachment-preview";

export type ComposerAttachmentPreview = {
  id: string;
  threadId: string;
  filename: string;
  url: string;
  mediaType?: string;
  file?: File;
  filepath?: string;
};

export function requestComposerAttachmentPreview(
  preview: ComposerAttachmentPreview,
) {
  window.dispatchEvent(
    new CustomEvent<ComposerAttachmentPreview>(
      COMPOSER_ATTACHMENT_PREVIEW_EVENT,
      { detail: preview },
    ),
  );
}
