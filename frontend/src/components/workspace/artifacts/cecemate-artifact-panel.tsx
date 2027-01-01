"use client";

import { LoaderCircleIcon, RotateCwIcon } from "lucide-react";
import {
  useEffect,
  useMemo,
  useState,
  type ReactElement,
  type ReactNode,
} from "react";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import {
  ComposerAssetIcon,
  composerFileIcon,
} from "@/components/workspace/cecemate/composer-assets";
import { urlOfArtifact } from "@/core/artifacts/utils";
import type { ArtifactEntry } from "@/core/threads/types";
import { getFileName } from "@/core/utils/files";
import { cn } from "@/lib/utils";

import { ArtifactDownloadButton } from "./artifact-download-button";
import { requestArtifactReference } from "./artifact-reference-event";
import type { ComposerAttachmentPreview } from "./composer-attachment-preview-event";
import { useArtifacts } from "./context";

const ASSET_ROOT = "/images/cecemate-home";

function formatArtifactCreatedAt(value: string | undefined) {
  if (!value) return "--";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "--";
  const pad = (part: number) => String(part).padStart(2, "0");
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

function artifactLookupKeys(value: string) {
  let decoded = value;
  try {
    decoded = decodeURIComponent(value);
  } catch {
    // Keep malformed percent escapes as their literal path.
  }
  const normalized = decoded.replaceAll("\\", "/");
  return [`path:${normalized}`, `name:${getFileName(normalized)}`] as const;
}

function ArtifactActionIcon({
  name,
  className,
}: {
  name: string;
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      className={cn("cecemate-artifact-action-icon", className)}
      style={{
        WebkitMaskImage: `url(${ASSET_ROOT}/${name})`,
        maskImage: `url(${ASSET_ROOT}/${name})`,
      }}
    />
  );
}

function ArtifactIconTooltip({
  children,
  label,
}: {
  children: ReactElement;
  label: string;
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent className="home-nav-tooltip" side="bottom" sideOffset={8}>
        {label}
      </TooltipContent>
    </Tooltip>
  );
}

export function CeceMateArtifactPanel({
  artifacts,
  artifactEntries,
  artifactCreatedAtFallback,
  composerPreview,
  composerPreviews = [],
  onCloseComposerPreview,
  onSelectComposerPreview,
  onClose,
  renderDetail,
  selectedArtifact,
  threadId,
}: {
  artifacts: string[];
  artifactEntries?: readonly ArtifactEntry[];
  artifactCreatedAtFallback?: ReadonlyMap<string, string>;
  composerPreview?: ComposerAttachmentPreview | null;
  composerPreviews?: readonly ComposerAttachmentPreview[];
  onCloseComposerPreview?: (id: string) => void;
  onSelectComposerPreview?: (id: string) => void;
  onClose: () => void;
  renderDetail: (filepath: string) => ReactNode;
  selectedArtifact: string | null;
  threadId: string;
}) {
  const { returnToList, select } = useArtifacts();
  const [fullscreen, setFullscreen] = useState(false);
  const [noticeVisible, setNoticeVisible] = useState(true);
  const [openedTabs, setOpenedTabs] = useState<string[]>([]);
  const [selectedFiles, setSelectedFiles] = useState<Set<string>>(new Set());
  const activeFile = composerPreview?.id ?? selectedArtifact;
  const composerPreviewsById = useMemo(
    () => new Map(composerPreviews.map((preview) => [preview.id, preview])),
    [composerPreviews],
  );

  useEffect(() => {
    if (!activeFile) return;
    setOpenedTabs((current) =>
      current.includes(activeFile) ? current : [...current, activeFile],
    );
  }, [activeFile]);

  useEffect(() => {
    const available = new Set(artifacts);
    for (const preview of composerPreviews) available.add(preview.id);
    setOpenedTabs((current) => current.filter((file) => available.has(file)));
    setSelectedFiles(
      (current) => new Set([...current].filter((file) => available.has(file))),
    );
  }, [artifacts, composerPreviews]);

  const allSelected =
    artifacts.length > 0 && selectedFiles.size === artifacts.length;
  const selectedCount = selectedFiles.size;
  const detailVisible = activeFile !== null;

  const displayNameOf = (file: string) =>
    composerPreviewsById.get(file)?.filename ?? getFileName(file);

  const activateFile = (file: string) => {
    if (composerPreviewsById.has(file)) onSelectComposerPreview?.(file);
    else select(file);
  };

  const selectedDownloads = useMemo(
    () => artifacts.filter((file) => selectedFiles.has(file)),
    [artifacts, selectedFiles],
  );
  const artifactCreatedAt = useMemo(() => {
    const createdAtByKey = new Map<string, string>();
    for (const [path, createdAt] of artifactCreatedAtFallback ?? []) {
      for (const key of artifactLookupKeys(path)) {
        createdAtByKey.set(key, createdAt);
      }
    }
    for (const artifact of artifactEntries ?? []) {
      if (artifact.created_at) {
        for (const key of artifactLookupKeys(artifact.real_ref)) {
          createdAtByKey.set(key, artifact.created_at);
        }
      }
    }
    return createdAtByKey;
  }, [artifactCreatedAtFallback, artifactEntries]);
  const createdAtOfArtifact = (file: string) => {
    for (const key of artifactLookupKeys(file)) {
      const createdAt = artifactCreatedAt.get(key);
      if (createdAt) return createdAt;
    }
    return undefined;
  };

  const handleOfArtifact = (file: string) => {
    const lookupKeys = new Set(artifactLookupKeys(file));
    const entry = artifactEntries?.find((artifact) =>
      artifactLookupKeys(artifact.real_ref).some((key) => lookupKeys.has(key)),
    );
    return entry?.handle ?? `legacy:${file}`;
  };

  const toggleFile = (file: string) => {
    setSelectedFiles((current) => {
      const next = new Set(current);
      if (next.has(file)) next.delete(file);
      else next.add(file);
      return next;
    });
  };

  const closeTab = (file: string) => {
    const nextTabs = openedTabs.filter((tab) => tab !== file);
    setOpenedTabs(nextTabs);
    if (composerPreviewsById.has(file)) onCloseComposerPreview?.(file);
    if (activeFile !== file) return;
    const fallback = nextTabs.at(-1);
    if (fallback) activateFile(fallback);
    else returnToList();
  };

  const downloadFile = (file: string) => {
    const link = document.createElement("a");
    link.href = urlOfArtifact({ filepath: file, threadId, download: true });
    link.download = getFileName(file);
    document.body.append(link);
    link.click();
    link.remove();
  };

  return (
    <section
      className={cn(
        "cecemate-artifact-panel",
        fullscreen && "cecemate-artifact-panel-fullscreen",
      )}
    >
      <header className="cecemate-artifact-panel-header">
        {detailVisible ? (
          <div className="cecemate-artifact-tabs" role="tablist">
            {openedTabs.map((file) => (
              <div
                className="cecemate-artifact-tab"
                data-active={file === activeFile}
                key={file}
                role="tab"
                aria-selected={file === activeFile}
              >
                <button
                  className="cecemate-artifact-tab-select"
                  onClick={() => activateFile(file)}
                  title={displayNameOf(file)}
                  type="button"
                >
                  <ComposerAssetIcon
                    name={composerFileIcon(displayNameOf(file))}
                    size={16}
                  />
                  <span>{displayNameOf(file)}</span>
                </button>
                <ArtifactIconTooltip label="关闭">
                  <button
                    aria-label={`关闭 ${displayNameOf(file)}`}
                    className="cecemate-artifact-tab-close"
                    onClick={() => closeTab(file)}
                    type="button"
                  >
                    <ArtifactActionIcon name="artifact-tab-close.svg" />
                  </button>
                </ArtifactIconTooltip>
              </div>
            ))}
          </div>
        ) : (
          <h2>所有产物</h2>
        )}
        <div className="cecemate-artifact-panel-actions">
          <ArtifactIconTooltip label={fullscreen ? "退出全屏" : "全屏"}>
            <button
              aria-label={fullscreen ? "退出全屏" : "全屏"}
              onClick={() => setFullscreen((value) => !value)}
              type="button"
            >
              <ArtifactActionIcon
                name={
                  fullscreen
                    ? "artifact-fullscreen-exit.svg"
                    : "artifact-fullscreen.svg"
                }
              />
            </button>
          </ArtifactIconTooltip>
          <ArtifactIconTooltip label="关闭">
            <button aria-label="关闭产物区" onClick={onClose} type="button">
              <ArtifactActionIcon name="artifact-close.svg" />
            </button>
          </ArtifactIconTooltip>
        </div>
      </header>

      {detailVisible && activeFile ? (
        <>
          <div className="cecemate-artifact-detail-toolbar">
            <span>{displayNameOf(activeFile).replace(/\.[^.]+$/, "")}</span>
            {!composerPreview && (
              <div>
                <ArtifactIconTooltip label="引用产物">
                  <button
                    aria-label="引用产物"
                    onClick={() =>
                      requestArtifactReference({
                        threadId,
                        artifactHandle: handleOfArtifact(activeFile),
                      })
                    }
                    type="button"
                  >
                    <ArtifactActionIcon name="artifact-at.svg" />
                  </button>
                </ArtifactIconTooltip>
                <ArtifactDownloadButton
                  threadId={threadId}
                  filepath={activeFile}
                  renderAction={({ text, preparing, failed, download }) => (
                    <ArtifactIconTooltip label={text}>
                      <button
                        aria-label={preparing || failed ? text : "下载产物"}
                        disabled={preparing}
                        onClick={download}
                        type="button"
                      >
                        {preparing ? (
                          <LoaderCircleIcon className="size-4 animate-spin" />
                        ) : failed ? (
                          <RotateCwIcon className="size-4 text-red-500" />
                        ) : (
                          <ArtifactActionIcon name="artifact-download.svg" />
                        )}
                      </button>
                    </ArtifactIconTooltip>
                  )}
                />
              </div>
            )}
          </div>
          <div className="cecemate-artifact-detail-content">
            {renderDetail(activeFile)}
          </div>
        </>
      ) : (
        <>
          {artifacts.length > 0 && (
            <div className="cecemate-artifact-selection-bar">
              <label>
                <input
                  checked={allSelected}
                  onChange={() =>
                    setSelectedFiles(
                      allSelected ? new Set() : new Set(artifacts),
                    )
                  }
                  type="checkbox"
                />
                <span>全选</span>
              </label>
              <span>
                已选中 <strong>{selectedCount}</strong> 项
              </span>
              {selectedCount > 0 && (
                <ArtifactIconTooltip label="下载已选产物">
                  <button
                    aria-label={`下载已选中的 ${selectedCount} 项产物`}
                    className="cecemate-artifact-selection-download"
                    onClick={() => selectedDownloads.forEach(downloadFile)}
                    type="button"
                  >
                    <ArtifactActionIcon name="artifact-download.svg" />
                  </button>
                </ArtifactIconTooltip>
              )}
            </div>
          )}

          <div className="cecemate-artifact-list-content">
            {artifacts.length === 0 ? (
              <div className="cecemate-artifact-empty">
                <span aria-hidden="true" />
                <p>暂无产物</p>
              </div>
            ) : (
              <ul className="cecemate-artifact-file-list">
                {artifacts.map((file) => {
                  const checked = selectedFiles.has(file);
                  return (
                    <li data-checked={checked} key={file}>
                      <label
                        className="cecemate-artifact-row-checkbox"
                        onClick={(event) => event.stopPropagation()}
                      >
                        <input
                          aria-label={`选择 ${getFileName(file)}`}
                          checked={checked}
                          onChange={() => toggleFile(file)}
                          type="checkbox"
                        />
                      </label>
                      <button
                        className="cecemate-artifact-row-main"
                        onClick={() => select(file)}
                        type="button"
                      >
                        <ComposerAssetIcon
                          name={composerFileIcon(getFileName(file))}
                          size={36}
                        />
                        <span className="cecemate-artifact-row-copy">
                          <strong>{getFileName(file)}</strong>
                          <small>
                            生成时间：
                            {formatArtifactCreatedAt(createdAtOfArtifact(file))}
                          </small>
                        </span>
                      </button>
                      <ArtifactDownloadButton
                        filepath={file}
                        threadId={threadId}
                        renderAction={({
                          text,
                          preparing,
                          failed,
                          download,
                        }) =>
                          preparing || failed ? (
                            <button
                              type="button"
                              disabled={preparing}
                              className="shrink-0 text-xs text-[#315df8]"
                              onClick={download}
                              aria-label={text + " " + getFileName(file)}
                            >
                              {text}
                            </button>
                          ) : (
                            <DropdownMenu>
                              <ArtifactIconTooltip label="更多操作">
                                <DropdownMenuTrigger asChild>
                                  <button
                                    aria-label={`${getFileName(file)} 更多操作`}
                                    className="cecemate-artifact-row-more"
                                    type="button"
                                  >
                                    <ArtifactActionIcon name="artifact-more.svg" />
                                  </button>
                                </DropdownMenuTrigger>
                              </ArtifactIconTooltip>
                              <DropdownMenuContent align="end">
                                <DropdownMenuItem onSelect={download}>
                                  下载
                                </DropdownMenuItem>
                              </DropdownMenuContent>
                            </DropdownMenu>
                          )
                        }
                      />
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </>
      )}

      {artifacts.length > 0 && noticeVisible && (
        <div className="cecemate-artifact-retention-notice">
          <span
            aria-label="产物文件请及时下载，30天后系统将自动清理"
            className="cecemate-artifact-retention-copy"
            role="img"
          />
          <ArtifactIconTooltip label="关闭提示">
            <button
              aria-label="关闭提示"
              onClick={() => setNoticeVisible(false)}
              type="button"
            >
              <ArtifactActionIcon name="artifact-notice-close.svg" />
            </button>
          </ArtifactIconTooltip>
        </div>
      )}
    </section>
  );
}
